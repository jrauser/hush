"""Shared test doubles: a FramePipeline with a fake classifier and extractor."""

import io
import tempfile
from unittest.mock import MagicMock

import numpy as np
from PIL import Image

from hush.frame_pipeline import FramePipeline
from hush.label_store import LabelStore
from hush.mute_fsm import MuteFSM


def make_jpeg_bytes(width=100, height=75):
    """Create minimal valid JPEG bytes."""
    img = Image.new("RGB", (width, height), color=(128, 128, 128))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def make_fake_pipeline(
    ad_prob=0.1, content_prob=0.8, neither_prob=0.1,
    mute_delay=2, unmute_delay=3,
):
    """Create a FramePipeline with a mocked classifier and extractor."""
    store = LabelStore(":memory:")
    hard_dir = tempfile.mkdtemp(prefix="hush_test_hard_")

    pipeline = FramePipeline.__new__(FramePipeline)
    pipeline.store = store
    pipeline.screenshot_dir = hard_dir
    pipeline._temp_dir = tempfile.mkdtemp(prefix="hush_test_")
    pipeline.prediction_override = None

    # Fake classifier
    clf = MagicMock()
    clf.classes_ = np.array([0, 1, 2])
    clf.predict_proba = MagicMock(
        return_value=np.array([[ad_prob, content_prob, neither_prob]])
    )
    pipeline._clf = clf
    pipeline._label_map = {"ad": 0, "content": 1, "neither": 2}
    pipeline._ad_class = 0

    # Fake extractor (just returns a dummy feature vector)
    pipeline.extractor_name = "clip"
    pipeline._extract = MagicMock(return_value=np.zeros((1, 2048)))

    # Real FSM
    pipeline.fsm = MuteFSM(mute_delay=mute_delay, unmute_delay=unmute_delay)

    return pipeline
