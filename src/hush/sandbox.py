"""Sandbox mode: synthetic frames and throwaway storage, for testing the UI.

`python -m hush.v2app --sandbox` swaps out the two ends of the system:

* Frames come from a `SyntheticSource` instead of the Chrome extension.
  Each one is text on a plain background saying what it really is and what
  the "model" says about it, both set from the sandbox controls.
* The database, screenshots and trained models live in a fresh directory
  under /tmp. Hush never deletes it; the OS clears /tmp on its own.

Everything in between (features, the mute FSM, corrections, retrain) runs
unchanged. See plans/09sandbox_plan.md, especially "Guarding the real data".
"""

import functools
import io
import logging
import os
import tempfile
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from PIL import Image, ImageDraw, ImageFont
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QRadioButton, QWidget

from hush.frame_pipeline import LABEL_NAMES
from hush.server import ExtensionState, FrameData

logger = logging.getLogger(__name__)

# Under /tmp on purpose: macOS's default temp dir is a long /var/folders/…
# path, and the point is a location you recognize at a glance.
SANDBOX_PARENT = "/tmp"
SANDBOX_DIR_PREFIX = "hush_sandbox_"

DEFAULT_LABEL = "content"
FRAME_SIZE = (640, 360)        # a typical extension capture
MARGIN = 24
LINE_SPACING = 1.15
WIDEST_LINE = "predicted: neither"  # the longest line a frame can show
BACKGROUND = (40, 40, 40)
TEXT_COLOR = (235, 235, 235)
JPEG_QUALITY = 85

BAR_STYLE = "background: #f39c12; color: #1a1a1a;"
MUTED_TEXT = "\U0001F507 Muted"
SOUND_ON_TEXT = "\U0001F50A Sound on"


class SandboxPathError(Exception):
    """A path the sandbox would write to is outside the sandbox directory."""


@dataclass(frozen=True)
class SandboxPaths:
    """Where a sandbox session writes. Every path is inside `root`."""
    root: str
    db: str
    screenshot_dir: str
    models_dir: str

    @classmethod
    def create(cls) -> "SandboxPaths":
        root = tempfile.mkdtemp(prefix=SANDBOX_DIR_PREFIX, dir=SANDBOX_PARENT)
        paths = cls(
            root=root,
            db=os.path.join(root, "hush.db"),
            screenshot_dir=os.path.join(root, "screenshots"),
            models_dir=os.path.join(root, "models"),
        )
        os.makedirs(paths.screenshot_dir)
        os.makedirs(paths.models_dir)
        return paths


def check_sandbox_paths(root: str, paths: Sequence[str]):
    """Raise SandboxPathError unless `root` is a sandbox dir and holds every path.

    Paths are compared after resolving symlinks and `..`, so nothing can
    escape the sandbox by a roundabout route.
    """
    real_root = os.path.realpath(root)
    real_parent = os.path.realpath(SANDBOX_PARENT)
    if (os.path.dirname(real_root) != real_parent
            or not os.path.basename(real_root).startswith(SANDBOX_DIR_PREFIX)):
        raise SandboxPathError(
            f"{root} is not a {SANDBOX_PARENT}/{SANDBOX_DIR_PREFIX}* directory"
        )
    for path in paths:
        real_path = os.path.realpath(path)
        if os.path.commonpath([real_path, real_root]) != real_root:
            raise SandboxPathError(f"{path} is outside the sandbox {root}")


@dataclass
class SandboxControls:
    """What the next synthetic frame really is, and what the model will say."""
    truth: str = DEFAULT_LABEL
    predicted: str = DEFAULT_LABEL


def _frame_lines(number: int, truth: str, predicted: str) -> list[str]:
    return [f"#{number}", f"true: {truth}", f"predicted: {predicted}"]


@functools.cache
def _frame_font() -> ImageFont.FreeTypeFont:
    """The largest font whose text still fits the frame, so thumbnails stay readable."""
    width, height = FRAME_SIZE
    n_lines = len(_frame_lines(0, "", ""))
    size = int((height - 2 * MARGIN) / (n_lines * LINE_SPACING))
    while ImageFont.load_default(size=size).getlength(WIDEST_LINE) > width - 2 * MARGIN:
        size -= 1
    return ImageFont.load_default(size=size)


def render_frame(number: int, truth: str, predicted: str) -> bytes:
    """A JPEG showing the frame number, its true label and the forced prediction."""
    img = Image.new("RGB", FRAME_SIZE, BACKGROUND)
    draw = ImageDraw.Draw(img)
    font = _frame_font()
    lines = _frame_lines(number, truth, predicted)
    line_height = font.size * LINE_SPACING
    top = (FRAME_SIZE[1] - line_height * len(lines)) / 2
    for i, line in enumerate(lines):
        draw.text((MARGIN, top + i * line_height), line, fill=TEXT_COLOR, font=font)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=JPEG_QUALITY)
    return buf.getvalue()


class SyntheticSource:
    """Stands in for HushServer: makes frames on a timer instead of receiving them.

    It offers the part of HushServer's interface that HushApp uses, so the
    rest of the app can't tell the difference. Mute and unmute only change
    `extension.muted`; there's no tab to make silent.
    """

    def __init__(
        self,
        controls: SandboxControls,
        on_frame: Callable[[FrameData], None],
        on_connection_change: Optional[Callable[[bool], None]] = None,
    ):
        self.controls = controls
        self.on_frame = on_frame
        self.on_connection_change = on_connection_change
        self.extension = ExtensionState(connected=True)
        self.frame_count = 0
        self._timer = QTimer()
        self._timer.timeout.connect(self.tick)

    def start(self):
        """Behave like an extension connecting, so the app starts capturing."""
        logger.info("Sandbox: synthetic frames ready")
        if self.on_connection_change:
            self.on_connection_change(True)

    def stop(self):
        self._timer.stop()

    def set_mode(self, mode: str, interval_sec: float = 2.0):
        self.extension.mode = mode
        self.extension.interval_sec = interval_sec
        if mode == "active":
            self._timer.start(round(interval_sec * 1000))
        else:
            self._timer.stop()
        logger.info("Sandbox: mode %s (every %.1fs)", mode, interval_sec)

    def mute(self):
        self.extension.muted = True
        logger.info("Sandbox: muted")

    def unmute(self):
        self.extension.muted = False
        logger.info("Sandbox: unmuted")

    def tick(self):
        """Make one frame from the current controls and deliver it."""
        self.frame_count += 1
        image = render_frame(self.frame_count, self.controls.truth, self.controls.predicted)
        self.on_frame(FrameData(image_bytes=image, timestamp="", tab_url="sandbox"))


class SandboxBar(QWidget):
    """The strip across the top of a sandbox window.

    It says loudly that this is the sandbox and where it writes, sets what
    the next frames are and what the model will say, and shows whether Hush
    has muted (there's no tab to hear it).
    """

    def __init__(self, controls: SandboxControls, sandbox_dir: str, parent=None):
        super().__init__(parent)
        self._controls = controls
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(BAR_STYLE)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 6, 16, 6)

        title = QLabel(f"<b>SANDBOX</b> \u00b7 writing to {sandbox_dir}")
        layout.addWidget(title)
        layout.addSpacing(24)
        self.truth_buttons = self._add_choice(layout, "True:", "truth")
        layout.addSpacing(16)
        self.predicted_buttons = self._add_choice(layout, "Predicted:", "predicted")
        layout.addStretch(1)
        self.mute_label = QLabel()
        layout.addWidget(self.mute_label)
        self.show_muted(False)

    def _add_choice(self, layout, caption: str, field: str) -> dict[str, QRadioButton]:
        """Radio buttons, one per label, that set `field` on the controls."""
        layout.addWidget(QLabel(caption))
        group = QButtonGroup(self)
        buttons = {}
        for label in LABEL_NAMES:
            button = QRadioButton(label)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keys stay with the grid
            button.setChecked(label == getattr(self._controls, field))
            button.clicked.connect(lambda _, lbl=label: self._choose(field, lbl))
            group.addButton(button)
            layout.addWidget(button)
            buttons[label] = button
        return buttons

    def _choose(self, field: str, label: str):
        setattr(self._controls, field, label)
        logger.info("Sandbox: %s is now %s", field, label)

    def show_muted(self, muted: bool):
        self.mute_label.setText(MUTED_TEXT if muted else SOUND_ON_TEXT)
