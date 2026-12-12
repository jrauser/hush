"""Frame processing pipeline — classify frames and drive the MuteFSM.

Receives raw JPEG bytes from the server, extracts features, classifies,
updates the FSM, and returns the action and metadata. Decoupled from both
the server and the GUI so it can be tested with a fake classifier.
"""

import io
import logging
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional, Sequence

import joblib
import numpy as np
import torch
import torch.nn as nn
import torchvision.transforms as transforms
from PIL import Image

from hush.label_store import LabelStore
from hush.mute_fsm import MuteFSM

logger = logging.getLogger(__name__)

SOURCE_MONITOR = "monitor"  # stored because you labeled it while monitoring
SOURCE_BULK = "bulk"        # stored by Bulk capture

LABEL_NAMES = ["ad", "content", "neither"]
UNCERTAIN_THRESH = 0.80
# A forced prediction gets this probability; the rest is shared by the others.
OVERRIDE_CONFIDENCE = 0.95

IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]


@dataclass
class FrameResult:
    """Result of processing a single frame."""
    path: str                     # temp file path (or permanent if relabeled)
    captured_at: str
    pred_label: str               # argmax prediction
    prob_ad: float                # P(ad)
    probs: list                   # [P(ad), P(content), P(neither)]
    uncertain: bool               # max(probs) < threshold
    fsm_action: Optional[str]     # 'mute', 'unmute', or None
    relabeled: bool = False       # you labeled it (it's stored, with your label)
    user_label: Optional[str] = None
    saved: bool = False           # Bulk capture stored it, label or not
    muted: bool = False           # FSM mute state after this frame
    features: Optional[np.ndarray] = None  # extractor output, shape [D]

    @property
    def frame_id(self) -> str:
        """Stable identifier: the file name, unchanged when relabel moves the file."""
        return os.path.basename(self.path)

    @property
    def stored(self) -> bool:
        """In screenshots/ and the database, not just a temp file."""
        return self.saved or self.relabeled

    @property
    def display_label(self) -> str:
        """The user's label if there is one, else the classifier's prediction."""
        return self.user_label if self.relabeled else self.pred_label


@dataclass(frozen=True)
class CorrectionRecord:
    """One relabel action on live frames, with what's needed to undo it."""
    label: str
    frames: tuple[FrameResult, ...]
    # Each frame's label before the action; None means it was unlabeled
    # (still a temp file with no DB row).
    previous_labels: tuple[Optional[str], ...]


def build_extractor(extractor_name: str, device):
    """Return a callable (PIL.Image) -> np.ndarray of shape [1, D]."""
    if extractor_name == "resnet50":
        import torchvision.models as tv_models

        model = tv_models.resnet50(weights="IMAGENET1K_V2")
        net = nn.Sequential(*list(model.children())[:-1])
        net.eval().to(device)
        tf = transforms.Compose([
            transforms.Resize(256),
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize(mean=IMAGENET_MEAN, std=IMAGENET_STD),
        ])

        def extract_resnet(img: Image.Image) -> np.ndarray:
            t = tf(img.convert("RGB")).unsqueeze(0).to(device)
            with torch.no_grad():
                return net(t).squeeze(-1).squeeze(-1).cpu().numpy()
        return extract_resnet

    if extractor_name == "clip":
        import warnings
        with warnings.catch_warnings():
            # openai-clip uses the deprecated pkg_resources API internally;
            # suppress until upstream fixes it.
            warnings.filterwarnings("ignore", message="pkg_resources is deprecated")
            import clip

        model, preprocess = clip.load("ViT-B/32", device=device)
        model.eval()

        def extract_clip(img: Image.Image) -> np.ndarray:
            t = preprocess(img.convert("RGB")).unsqueeze(0).to(device)
            with torch.no_grad():
                return model.encode_image(t).float().cpu().numpy()
        return extract_clip

    raise ValueError(f"Unknown extractor: {extractor_name!r}")


def load_model(model_path: str) -> dict:
    """Load and validate a model bundle.

    Returns dict with keys: classifier, extractor, label_map, label_names, etc.
    Raises FileNotFoundError or ValueError on problems.
    """
    if not os.path.isfile(model_path):
        raise FileNotFoundError(f"Model file not found: {model_path}")

    bundle = joblib.load(model_path)
    if not isinstance(bundle, dict):
        raise ValueError(f"Model file is not a valid bundle: {model_path}")

    required_keys = {"classifier", "label_map"}
    missing = required_keys - set(bundle.keys())
    if missing:
        raise ValueError(
            f"Model bundle missing required keys: {missing}"
        )

    return bundle


DEFAULT_BUNDLE_EXTRACTOR = "resnet50"  # bundles predating the 'extractor' key


def bundle_extractor(bundle: dict) -> str:
    """Name of the feature extractor a model bundle was trained with."""
    return bundle.get("extractor", DEFAULT_BUNDLE_EXTRACTOR)


def forced_probs(label: str) -> np.ndarray:
    """Confident class probabilities for `label`, as if a model had said it."""
    probs = np.full(len(LABEL_NAMES), (1 - OVERRIDE_CONFIDENCE) / (len(LABEL_NAMES) - 1))
    probs[LABEL_NAMES.index(label)] = OVERRIDE_CONFIDENCE
    return probs


class FramePipeline:
    """Processes incoming frames: classify, update FSM, manage temp files."""

    def __init__(
        self,
        bundle: dict,
        store: LabelStore,
        screenshot_dir: str = "screenshots",
        mute_delay: int = 2,
        unmute_delay: int = 3,
        prediction_override: Optional[Callable[[], Optional[str]]] = None,
    ):
        """Args:
            bundle: a validated model bundle, as returned by load_model().
            prediction_override: returns a label to report instead of the
                classifier's prediction, or None to keep it. Sandbox only.
        """
        self.store = store
        self.prediction_override = prediction_override
        self.screenshot_dir = screenshot_dir
        os.makedirs(screenshot_dir, exist_ok=True)

        self._set_classifier(bundle)

        # Feature extractor — prefer MPS (Apple Silicon) → CUDA → CPU
        if torch.backends.mps.is_available():
            device = torch.device("mps")
        elif torch.cuda.is_available():
            device = torch.device("cuda")
        else:
            device = torch.device("cpu")
        self.extractor_name = bundle_extractor(bundle)
        self._extract = build_extractor(self.extractor_name, device)

        # FSM
        self.fsm = MuteFSM(mute_delay=mute_delay, unmute_delay=unmute_delay)

        # Temp directory for non-relabeled frames
        self._temp_dir = tempfile.mkdtemp(prefix="hush_v2_")

    def _set_classifier(self, bundle: dict):
        self._clf = bundle["classifier"]
        self._label_map = bundle["label_map"]
        self._ad_class = self._label_map["ad"]

    def can_swap(self, bundle: dict) -> bool:
        """True if the bundle's classifier can consume this pipeline's features."""
        return bundle_extractor(bundle) == self.extractor_name

    def swap_classifier(self, bundle: dict):
        """Replace the classifier, keeping the extractor, FSM and temp frames.

        Lets a new model take over mid-stream without reloading the feature
        extractor or forgetting the current mute state.

        Raises:
            ValueError: if the bundle was trained with a different extractor,
                since its classifier can't consume this pipeline's features.
        """
        if not self.can_swap(bundle):
            raise ValueError(
                f"Model uses extractor {bundle_extractor(bundle)!r}, "
                f"pipeline has {self.extractor_name!r}"
            )
        self._set_classifier(bundle)

    def process_frame(
        self,
        image_bytes: bytes,
        timestamp: str = "",
        user_unmuted: bool = False,
        user_muted: bool = False,
    ) -> FrameResult:
        """Classify a frame and update the FSM.

        Args:
            image_bytes: Raw JPEG bytes from the extension.
            timestamp: ISO 8601 timestamp from the extension.
            user_unmuted: True if the user manually unmuted since last frame.
            user_muted: True if the user manually muted since last frame.

        Returns:
            FrameResult with classification and FSM action.
        """
        if not timestamp:
            timestamp = datetime.now().isoformat()

        # Save to temp file (microsecond precision avoids collisions)
        now = datetime.now()
        fname = now.strftime("%Y%m%d_%H%M%S") + f"_{now.microsecond:06d}.jpg"
        path = os.path.join(self._temp_dir, fname)
        with open(path, "wb") as f:
            f.write(image_bytes)

        # Classify
        img = Image.open(io.BytesIO(image_bytes))
        feat = self._extract(img)
        raw = self._clf.predict_proba(feat)

        probs3 = np.zeros(3)
        for col, cls in enumerate(self._clf.classes_):
            probs3[cls] = raw[0, col]
        forced = self.prediction_override() if self.prediction_override else None
        if forced is not None:
            probs3 = forced_probs(forced)

        pred_label = LABEL_NAMES[int(np.argmax(probs3))]
        prob_ad = float(probs3[self._ad_class])
        uncertain = float(np.max(probs3)) < UNCERTAIN_THRESH

        # FSM decision
        action = self.fsm.update(
            pred_label,
            user_unmuted=user_unmuted,
            user_muted=user_muted,
        )

        return FrameResult(
            path=path,
            captured_at=timestamp,
            pred_label=pred_label,
            prob_ad=prob_ad,
            probs=probs3.tolist(),
            uncertain=uncertain,
            fsm_action=action,
            muted=self.fsm.muted,
            features=feat[0],
        )

    def relabel_frames(self, results: Sequence[FrameResult], label: str) -> CorrectionRecord:
        """Label live frames, persisting any that were still temp files.

        Returns a record that undo_correction() can reverse.
        """
        previous = tuple(r.user_label if r.relabeled else None for r in results)
        for result in results:
            if result.relabeled:
                self.store.set_label(result.path, label)
                result.user_label = label
            else:
                self.relabel_frame(result, label)
        return CorrectionRecord(label, tuple(results), previous)

    def undo_correction(self, record: CorrectionRecord):
        """Restore every frame in the record to its state before the action."""
        for result, previous in zip(record.frames, record.previous_labels):
            if previous is None:
                self.unrelabel_frame(result)
            else:
                self.store.set_label(result.path, previous)
                result.user_label = previous

    def save_frame(self, result: FrameResult):
        """Store a frame for labeling later (Bulk capture), without a label."""
        if not result.stored:
            self._store_frame(result, source=SOURCE_BULK)
        result.saved = True

    def relabel_frame(self, result: FrameResult, label: str):
        """Label a frame, storing it first if it's still a temp file."""
        if result.relabeled:
            return
        if not result.stored:
            self._store_frame(result, source=SOURCE_MONITOR)
        result.relabeled = True
        result.user_label = label
        self.store.set_label(result.path, label)

    def _store_frame(self, result: FrameResult, source: str):
        """Move a temp frame into screenshots/ and add its database row."""
        dest = os.path.join(self.screenshot_dir, os.path.basename(result.path))
        shutil.move(result.path, dest)
        result.path = dest
        self.store.add_screenshot(dest, result.captured_at, source=source)

    def unrelabel_frame(self, result: FrameResult):
        """Reverse relabel_frame().

        A frame Bulk capture saved stays saved, just without a label. Any other
        loses its DB row and goes back to temp, where it ages out of history
        and is deleted like any other unlabeled frame.
        """
        if not result.relabeled:
            return
        result.relabeled = False
        result.user_label = None
        if result.saved:
            self.store.clear_labels_bulk([result.path])
            return

        self.store.delete_screenshots([result.path])
        dest = os.path.join(self._temp_dir, os.path.basename(result.path))
        shutil.move(result.path, dest)

        result.path = dest

    def delete_temp_file(self, result: FrameResult):
        """Delete a temp frame file (called when it ages out of history)."""
        if not result.stored:
            try:
                os.remove(result.path)
            except OSError:
                pass

    def cleanup(self):
        """Remove the temp directory. Call on shutdown."""
        try:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
        except OSError:
            pass
