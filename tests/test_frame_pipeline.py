"""Tests for the frame processing pipeline.

Uses a fake classifier to test the classify → FSM → action chain
without requiring a real model or GPU.
"""

import io
import os
import tempfile
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import torch
from PIL import Image

from hush.frame_pipeline import FramePipeline, build_extractor, bundle_extractor
from hush.label_store import LabelStore


def _make_jpeg_bytes(width=100, height=75):
    """Create minimal valid JPEG bytes."""
    img = Image.new("RGB", (width, height), color=(128, 128, 128))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def _make_fake_pipeline(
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
    from hush.mute_fsm import MuteFSM
    pipeline.fsm = MuteFSM(mute_delay=mute_delay, unmute_delay=unmute_delay)

    return pipeline


class TestFrameClassification:
    def test_frame_classified_as_content(self):
        pipeline = _make_fake_pipeline(ad_prob=0.05, content_prob=0.90, neither_prob=0.05)
        result = pipeline.process_frame(_make_jpeg_bytes())
        assert result.pred_label == "content"
        assert result.prob_ad == pytest.approx(0.05)
        assert not result.uncertain

    def test_frame_classified_as_ad(self):
        pipeline = _make_fake_pipeline(ad_prob=0.90, content_prob=0.05, neither_prob=0.05)
        result = pipeline.process_frame(_make_jpeg_bytes())
        assert result.pred_label == "ad"
        assert result.prob_ad == pytest.approx(0.90)

    def test_uncertain_frame_flagged(self):
        pipeline = _make_fake_pipeline(ad_prob=0.4, content_prob=0.35, neither_prob=0.25)
        result = pipeline.process_frame(_make_jpeg_bytes())
        assert result.uncertain is True

    def test_certain_frame_not_flagged(self):
        pipeline = _make_fake_pipeline(ad_prob=0.05, content_prob=0.90, neither_prob=0.05)
        result = pipeline.process_frame(_make_jpeg_bytes())
        assert result.uncertain is False


class TestFSMIntegration:
    def test_mute_after_ad_streak(self):
        pipeline = _make_fake_pipeline(ad_prob=0.95, content_prob=0.03, neither_prob=0.02,
                                       mute_delay=2)
        r1 = pipeline.process_frame(_make_jpeg_bytes())
        assert r1.fsm_action is None
        r2 = pipeline.process_frame(_make_jpeg_bytes())
        assert r2.fsm_action == "mute"

    def test_unmute_after_content_streak(self):
        pipeline = _make_fake_pipeline(ad_prob=0.95, content_prob=0.03, neither_prob=0.02,
                                       mute_delay=1, unmute_delay=2)
        # Trigger mute
        pipeline.process_frame(_make_jpeg_bytes())
        assert pipeline.fsm.muted is True

        # Switch classifier to content
        pipeline._clf.predict_proba.return_value = np.array([[0.03, 0.95, 0.02]])
        r1 = pipeline.process_frame(_make_jpeg_bytes())
        assert r1.fsm_action is None
        r2 = pipeline.process_frame(_make_jpeg_bytes())
        assert r2.fsm_action == "unmute"


class TestFrameStorage:
    def test_temp_file_created(self):
        pipeline = _make_fake_pipeline()
        result = pipeline.process_frame(_make_jpeg_bytes())
        assert os.path.isfile(result.path)
        assert result.path.startswith(pipeline._temp_dir)

    def test_temp_file_deleted(self):
        pipeline = _make_fake_pipeline()
        result = pipeline.process_frame(_make_jpeg_bytes())
        path = result.path
        assert os.path.isfile(path)
        pipeline.delete_temp_file(result)
        assert not os.path.isfile(path)

    def test_relabeled_frame_persisted(self):
        pipeline = _make_fake_pipeline()
        result = pipeline.process_frame(_make_jpeg_bytes())
        original_path = result.path

        pipeline.relabel_frame(result, "ad")
        assert result.relabeled is True
        assert result.user_label == "ad"
        assert result.path.startswith(pipeline.screenshot_dir)
        assert os.path.isfile(result.path)
        assert not os.path.isfile(original_path)

        # Should be in the database
        row = pipeline.store.get_by_filename(result.path)
        assert row is not None
        assert row["label"] == "ad"

    def test_relabeled_frame_not_deleted(self):
        pipeline = _make_fake_pipeline()
        result = pipeline.process_frame(_make_jpeg_bytes())
        pipeline.relabel_frame(result, "content")
        path = result.path
        # delete_temp_file should not delete relabeled frames
        pipeline.delete_temp_file(result)
        assert os.path.isfile(path)

    def test_double_relabel_is_noop(self):
        pipeline = _make_fake_pipeline()
        result = pipeline.process_frame(_make_jpeg_bytes())
        pipeline.relabel_frame(result, "ad")
        first_path = result.path
        # Second relabel should be a no-op
        pipeline.relabel_frame(result, "content")
        assert result.user_label == "ad"
        assert result.path == first_path


class TestFrameRecords:
    def test_records_mute_state_after_frame(self):
        pipeline = _make_fake_pipeline(ad_prob=0.95, content_prob=0.03,
                                       neither_prob=0.02, mute_delay=2)
        first = pipeline.process_frame(_make_jpeg_bytes())
        second = pipeline.process_frame(_make_jpeg_bytes())
        assert first.muted is False
        assert second.muted is True

    def test_keeps_feature_vector(self):
        pipeline = _make_fake_pipeline()
        pipeline._extract.return_value = np.arange(6, dtype=float).reshape(1, 6)
        result = pipeline.process_frame(_make_jpeg_bytes())
        np.testing.assert_array_equal(result.features, np.arange(6))


class TestRelabelAndUndo:
    def test_relabel_frames_persists_temp_frames(self):
        pipeline = _make_fake_pipeline()
        frames = [pipeline.process_frame(_make_jpeg_bytes()) for _ in range(3)]

        record = pipeline.relabel_frames(frames, "content")

        assert record.previous_labels == (None, None, None)
        for frame in frames:
            assert frame.relabeled and frame.user_label == "content"
            assert pipeline.store.get_by_filename(frame.path)["label"] == "content"

    def test_relabel_frames_updates_already_labeled(self):
        pipeline = _make_fake_pipeline()
        frame = pipeline.process_frame(_make_jpeg_bytes())
        pipeline.relabel_frames([frame], "ad")

        record = pipeline.relabel_frames([frame], "content")

        assert record.previous_labels == ("ad",)
        assert frame.user_label == "content"
        assert pipeline.store.get_by_filename(frame.path)["label"] == "content"

    def test_undo_returns_new_labels_to_temp(self):
        pipeline = _make_fake_pipeline()
        frame = pipeline.process_frame(_make_jpeg_bytes())
        record = pipeline.relabel_frames([frame], "content")
        saved_path = frame.path

        pipeline.undo_correction(record)

        assert not frame.relabeled
        assert frame.user_label is None
        assert frame.path.startswith(pipeline._temp_dir)
        assert os.path.isfile(frame.path)
        assert not os.path.exists(saved_path)
        assert pipeline.store.get_by_filename(saved_path) is None

    def test_undone_frame_ages_out_normally(self):
        pipeline = _make_fake_pipeline()
        frame = pipeline.process_frame(_make_jpeg_bytes())
        pipeline.undo_correction(pipeline.relabel_frames([frame], "ad"))
        pipeline.delete_temp_file(frame)
        assert not os.path.exists(frame.path)

    def test_undo_restores_previous_label(self):
        pipeline = _make_fake_pipeline()
        frame = pipeline.process_frame(_make_jpeg_bytes())
        pipeline.relabel_frames([frame], "ad")
        record = pipeline.relabel_frames([frame], "content")

        pipeline.undo_correction(record)

        assert frame.relabeled and frame.user_label == "ad"
        assert pipeline.store.get_by_filename(frame.path)["label"] == "ad"

    def test_undo_mixed_record(self):
        pipeline = _make_fake_pipeline()
        old, new = (pipeline.process_frame(_make_jpeg_bytes()) for _ in range(2))
        pipeline.relabel_frames([old], "neither")
        record = pipeline.relabel_frames([old, new], "content")

        pipeline.undo_correction(record)

        assert old.user_label == "neither"
        assert not new.relabeled

    def test_unrelabel_unlabeled_frame_is_noop(self):
        pipeline = _make_fake_pipeline()
        frame = pipeline.process_frame(_make_jpeg_bytes())
        path = frame.path
        pipeline.unrelabel_frame(frame)
        assert frame.path == path and os.path.isfile(path)


def _make_bundle(probs, extractor="clip"):
    """A model bundle whose classifier always returns `probs`."""
    clf = MagicMock()
    clf.classes_ = np.array([0, 1, 2])
    clf.predict_proba = MagicMock(return_value=np.array([probs]))
    return {
        "classifier": clf,
        "label_map": {"ad": 0, "content": 1, "neither": 2},
        "extractor": extractor,
    }


AD_PROBS = [0.95, 0.03, 0.02]
CONTENT_PROBS = [0.03, 0.95, 0.02]


class TestBundleExtractor:
    def test_reads_extractor_key(self):
        assert bundle_extractor({"extractor": "clip"}) == "clip"

    def test_legacy_bundle_defaults_to_resnet(self):
        assert bundle_extractor({}) == "resnet50"


class TestSwapClassifier:
    def test_new_classifier_used_for_next_frame(self):
        pipeline = _make_fake_pipeline(*CONTENT_PROBS)
        pipeline.swap_classifier(_make_bundle(AD_PROBS))
        result = pipeline.process_frame(_make_jpeg_bytes())
        assert result.pred_label == "ad"

    def test_mute_state_survives_swap(self):
        pipeline = _make_fake_pipeline(*AD_PROBS, mute_delay=1)
        pipeline.process_frame(_make_jpeg_bytes())
        assert pipeline.fsm.muted

        pipeline.swap_classifier(_make_bundle(CONTENT_PROBS))

        assert pipeline.fsm.muted
        # The swapped-in model can still drive the unmute.
        actions = [pipeline.process_frame(_make_jpeg_bytes()).fsm_action
                   for _ in range(pipeline.fsm.unmute_delay)]
        assert actions[-1] == "unmute"

    def test_override_survives_swap(self):
        pipeline = _make_fake_pipeline(*AD_PROBS, mute_delay=1)
        pipeline.process_frame(_make_jpeg_bytes())
        pipeline.process_frame(_make_jpeg_bytes(), user_unmuted=True)
        assert pipeline.fsm.override

        pipeline.swap_classifier(_make_bundle(AD_PROBS))

        assert pipeline.fsm.override
        assert pipeline.process_frame(_make_jpeg_bytes()).fsm_action is None

    def test_temp_frames_survive_swap(self):
        pipeline = _make_fake_pipeline()
        result = pipeline.process_frame(_make_jpeg_bytes())
        temp_dir = pipeline._temp_dir

        pipeline.swap_classifier(_make_bundle(CONTENT_PROBS))

        assert pipeline._temp_dir == temp_dir
        assert os.path.isfile(result.path)

    def test_different_extractor_rejected(self):
        pipeline = _make_fake_pipeline(*CONTENT_PROBS)
        bundle = _make_bundle(AD_PROBS, extractor="resnet50")
        assert not pipeline.can_swap(bundle)
        with pytest.raises(ValueError, match="extractor"):
            pipeline.swap_classifier(bundle)
        # Rejected swap leaves the old classifier in place.
        assert pipeline.process_frame(_make_jpeg_bytes()).pred_label == "content"


class TestBuildExtractor:
    def test_unknown_extractor_raises(self):
        with pytest.raises(ValueError, match="Unknown extractor"):
            build_extractor("nonexistent", torch.device("cpu"))

    def test_clip_extractor_returns_512_dim(self):
        """build_extractor('clip') wraps CLIP and returns a [1, 512] vector."""
        fake_model = MagicMock()
        fake_model.encode_image.return_value = torch.zeros(1, 512)
        fake_preprocess = MagicMock(return_value=torch.zeros(3, 224, 224))

        with patch("clip.load", return_value=(fake_model, fake_preprocess)):
            extractor = build_extractor("clip", torch.device("cpu"))

        img = Image.new("RGB", (100, 75))
        result = extractor(img)
        assert result.shape == (1, 512)
