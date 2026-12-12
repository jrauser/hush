"""Tests for HushApp's phone-remote command handlers.

Runs the real handler methods on a stand-in class with only the state they
use, so no QApplication or widgets are needed. The pipeline is the shared
fake (real FSM and storage, fake classifier).
"""

import os
from collections import deque
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from hush.corrections import EDGE_START
from hush.remote_server import (
    CMD_MISSED_AD_CANCEL, CMD_MISSED_AD_END, CMD_MISSED_AD_MARK, CMD_MISSED_AD_NUDGE,
    CMD_MISSED_AD_START, CMD_RELABEL, CMD_RETRAIN, CMD_UNDO, CMD_WRONG_MUTE,
    TRAINING_DONE, TRAINING_FAILED, TRAINING_RUNNING, RemoteTraining,
)
from hush.corrections import frames_for_seconds
from hush.live_display import LiveDisplay
from hush.v2app import LIVE_DISPLAY_SIZE, MODE_BULK, MODE_LIVE, WRONG_MUTE_HOLD_S, HushApp
from tests.fakes import make_fake_pipeline, make_jpeg_bytes

AD = [0.95, 0.03, 0.02]
CONTENT = [0.03, 0.95, 0.02]
HOLD_FRAMES = frames_for_seconds(WRONG_MUTE_HOLD_S, 2.0)  # FakeApp's interval


class FakeApp:
    """Borrows HushApp's handlers; everything else is a stub."""
    _on_remote_command = HushApp._on_remote_command
    _run_correction = HushApp._run_correction
    _fixable_mute_episode = HushApp._fixable_mute_episode
    _fix_wrong_mute = HushApp._fix_wrong_mute
    _undo_correction = HushApp._undo_correction
    _relabel_frame_by_id = HushApp._relabel_frame_by_id
    _can_start_missed_ad = HushApp._can_start_missed_ad
    _monitor_state = HushApp._monitor_state
    _start_missed_ad = HushApp._start_missed_ad
    _end_missed_ad = HushApp._end_missed_ad
    _nudge_missed_ad = HushApp._nudge_missed_ad
    _mark_missed_ad = HushApp._mark_missed_ad
    _cancel_missed_ad = HushApp._cancel_missed_ad
    _unmute_after_missed_ad = HushApp._unmute_after_missed_ad
    _retrain = HushApp._retrain
    _on_retrain_progress = HushApp._on_retrain_progress
    _on_retrain_finished = HushApp._on_retrain_finished
    _on_retrain_failed = HushApp._on_retrain_failed
    _auc_of_model = HushApp._auc_of_model
    _describe_model = HushApp._describe_model

    def __init__(self, pipeline):
        self._pipeline = pipeline
        self._history = deque()
        self._server = MagicMock()
        self._mode = MODE_LIVE
        self._pending_user_unmuted = False
        self._pending_user_muted = False
        self._last_correction = None
        self._corrected_mute_id = None
        self._missed_ad = None
        self._missed_ad_muted = False
        self._train_worker = None
        self._training = RemoteTraining()
        self._model_path = "models/old.joblib"
        self._store = MagicMock()
        self._store.get_training_runs.return_value = [
            {"model_path": "models/old.joblib", "cv_auc_mean": 0.95},
        ]
        self.args = SimpleNamespace(interval=2.0, db="hush.db", models_dir="models")
        self._load_model = MagicMock()
        self._publish_remote = MagicMock()
        self._render_grid = MagicMock()
        self._select_missed_ad = MagicMock()  # no desktop grid here
        self._sel = MagicMock()
        self._sync_live_display = MagicMock()
        self.training_data_changed = MagicMock()
        self._live_display = LiveDisplay(LIVE_DISPLAY_SIZE)
        self._update_status = MagicMock()
        self._toggle_pause_live = MagicMock()

    def feed(self, *probs_per_frame):
        """Run frames through the pipeline into the history."""
        for probs in probs_per_frame:
            self._pipeline._clf.predict_proba.return_value = np.array([probs])
            self._history.append(self._pipeline.process_frame(make_jpeg_bytes()))
        return list(self._history)


@pytest.fixture
def app():
    return FakeApp(make_fake_pipeline(mute_delay=2, unmute_delay=3))


class TestWrongMute:
    def test_while_muted_unmutes_and_relabels_episode(self, app):
        frames = app.feed(CONTENT, CONTENT, AD, AD, AD)
        assert app._pipeline.fsm.muted

        app._on_remote_command(CMD_WRONG_MUTE, {})

        app._server.unmute.assert_called_once()
        assert not app._pipeline.fsm.muted
        assert app._pipeline.fsm.hold is not None
        assert [f.relabeled for f in frames] == [False, False, True, True, True]
        assert all(f.user_label == "content" for f in frames[2:])
        assert app._pipeline.store.get_by_filename(frames[2].path)["label"] == "content"

    def test_after_fsm_unmuted_relabels_without_unmuting(self, app):
        frames = app.feed(AD, AD, CONTENT, CONTENT, CONTENT, CONTENT)
        assert not app._pipeline.fsm.muted

        app._on_remote_command(CMD_WRONG_MUTE, {})

        app._server.unmute.assert_not_called()
        assert app._pipeline.fsm.hold is not None  # still wary: it misread the screen
        # The ad streak plus the frames while muted; not the unmute frame or later.
        assert [f.relabeled for f in frames] == [True, True, True, True, False, False]

    def test_available_shortly_after_hush_unmutes(self, app):
        app.feed(AD, AD, CONTENT, CONTENT, CONTENT)  # Hush unmutes on the last one
        assert not app._pipeline.fsm.muted
        app.feed(CONTENT, CONTENT)  # 4 s after the unmute, with 2 s frames
        assert app._fixable_mute_episode() is not None

    def test_not_available_once_the_moment_has_passed(self, app):
        app.feed(AD, AD, CONTENT, CONTENT, CONTENT, CONTENT, CONTENT, CONTENT)  # 6 s after
        assert app._fixable_mute_episode() is None
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert app._last_correction is None
        assert app._pipeline.fsm.hold is None

    def test_available_however_long_hush_stays_muted(self, app):
        app.feed(*[AD] * 40)
        assert app._fixable_mute_episode() is not None

    def test_second_press_is_noop(self, app):
        app.feed(AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        first = app._last_correction

        app._on_remote_command(CMD_WRONG_MUTE, {})

        assert app._last_correction is first
        assert app._server.unmute.call_count == 1

    def test_no_episode_does_nothing(self, app):
        app.feed(CONTENT, CONTENT)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert app._last_correction is None
        app._server.unmute.assert_not_called()

    def test_new_mute_after_correction_can_be_fixed(self, app):
        app.feed(AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        # The FSM holds until a long content run, then a new ad mutes.
        app.feed(*[CONTENT] * HOLD_FRAMES, AD, AD)
        assert app._fixable_mute_episode() is not None

    def test_holds_through_a_flapping_bio(self, app):
        app.feed(AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        for _ in range(5):  # short content runs, then ad again: a bio
            app.feed(CONTENT, CONTENT, CONTENT, AD, AD, AD)
        assert not app._pipeline.fsm.muted
        app._server.mute.assert_not_called()

    def test_hold_length_follows_the_interval(self, app):
        app.args.interval = 1.0
        app.feed(AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert app._pipeline.fsm.hold.content_run == WRONG_MUTE_HOLD_S


class TestUndo:
    def test_undo_wrong_mute(self, app):
        frames = app.feed(CONTENT, AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})

        app._on_remote_command(CMD_UNDO, {})

        assert not any(f.relabeled for f in frames)
        assert app._last_correction is None
        # The episode can be corrected again.
        assert app._fixable_mute_episode() is not None

    def test_undo_with_nothing_to_undo(self, app):
        app.feed(CONTENT)
        app._on_remote_command(CMD_UNDO, {})
        assert app._last_correction is None


class TestRelabel:
    def test_relabels_frame_by_id(self, app):
        frames = app.feed(CONTENT, CONTENT)
        app._on_remote_command(CMD_RELABEL, {"frame_id": frames[0].frame_id, "label": "ad"})
        assert frames[0].user_label == "ad"
        assert app._last_correction.frames == (frames[0],)

    def test_unknown_frame_is_ignored(self, app):
        app.feed(CONTENT)
        app._on_remote_command(CMD_RELABEL, {"frame_id": "gone.jpg", "label": "ad"})
        assert app._last_correction is None


class TestDispatch:
    def test_refreshes_ui_after_command(self, app):
        app.feed(CONTENT)
        app._on_remote_command(CMD_UNDO, {})
        app._render_grid.assert_called_once()
        app._update_status.assert_called_once()

    def test_ignored_outside_live_mode(self, app):
        app.feed(AD, AD)
        app._mode = MODE_BULK
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert app._last_correction is None

    def test_unknown_command_ignored(self, app):
        app._on_remote_command("explode", {})
        app._render_grid.assert_not_called()


class TestMissedAd:
    def test_start_mutes_through_manual_mute_path(self, app):
        app.feed(*[CONTENT] * 10)
        app._on_remote_command(CMD_MISSED_AD_START, {})
        app._server.mute.assert_called_once()
        assert app._pending_user_muted
        assert app._missed_ad.is_open

    def test_second_start_ignored(self, app):
        app.feed(*[CONTENT] * 10)
        app._on_remote_command(CMD_MISSED_AD_START, {})
        first = app._missed_ad
        app._on_remote_command(CMD_MISSED_AD_START, {})
        assert app._missed_ad is first
        assert app._server.mute.call_count == 1

    def test_end_before_any_frame_cancels_pending_mute(self, app):
        app.feed(*[CONTENT] * 10)
        app._on_remote_command(CMD_MISSED_AD_START, {})
        app._on_remote_command(CMD_MISSED_AD_END, {})
        app._server.unmute.assert_called_once()
        assert not app._pending_user_muted
        assert not app._pending_user_unmuted

    def test_end_after_fsm_saw_mute_unmutes_manually(self, app):
        app.feed(*[CONTENT] * 10)
        app._on_remote_command(CMD_MISSED_AD_START, {})
        app._pending_user_muted = False  # consumed by the next frame
        app._on_remote_command(CMD_MISSED_AD_END, {})
        assert app._pending_user_unmuted
        assert not app._missed_ad.is_open

    def test_mark_labels_range_as_ad(self, app):
        frames = app.feed(*[CONTENT] * 10)
        app._on_remote_command(CMD_MISSED_AD_START, {})
        app._on_remote_command(CMD_MISSED_AD_NUDGE, {"edge": EDGE_START, "delta": -1})
        app._on_remote_command(CMD_MISSED_AD_MARK, {})

        # Uniform fake features: fallback start 5 frames back, nudged one earlier.
        assert [f.user_label for f in frames] == [None] * 4 + ["ad"] * 6
        assert app._missed_ad is None
        assert app._last_correction.label == "ad"
        app._server.unmute.assert_called_once()  # marking an open range ends it

    def test_mark_is_undoable(self, app):
        frames = app.feed(*[CONTENT] * 10)
        app._on_remote_command(CMD_MISSED_AD_START, {})
        app._on_remote_command(CMD_MISSED_AD_MARK, {})
        app._on_remote_command(CMD_UNDO, {})
        assert not any(f.relabeled for f in frames)

    def test_cancel_unmutes_and_labels_nothing(self, app):
        frames = app.feed(*[CONTENT] * 10)
        app._on_remote_command(CMD_MISSED_AD_START, {})
        app._on_remote_command(CMD_MISSED_AD_CANCEL, {})
        app._server.unmute.assert_called_once()
        assert app._missed_ad is None
        assert not any(f.relabeled for f in frames)

    def test_start_is_refused_while_hush_has_muted(self, app):
        app.feed(AD, AD)  # Hush muted on its own: the ad wasn't missed
        app._on_remote_command(CMD_MISSED_AD_START, {})
        assert app._missed_ad is None
        app._server.mute.assert_not_called()


@pytest.fixture
def worker_cls():
    with patch("hush.v2app.TrainWorker") as cls:
        yield cls


class TestRetrain:
    def test_starts_worker_with_pipeline_extractor(self, app, worker_cls):
        app.feed(CONTENT)
        app._on_remote_command(CMD_RETRAIN, {})
        worker_cls.assert_called_once()
        assert worker_cls.call_args.kwargs["extractor_name"] == "clip"
        worker_cls.return_value.start.assert_called_once()
        assert app._training.state == TRAINING_RUNNING

    def test_saves_the_model_in_the_apps_models_dir(self, app, worker_cls):
        app.args.models_dir = "/somewhere/models"
        app.feed(CONTENT)
        app._on_remote_command(CMD_RETRAIN, {})
        model_out = worker_cls.call_args.kwargs["model_out"]
        assert os.path.dirname(model_out) == "/somewhere/models"

    def test_second_request_while_running_ignored(self, app, worker_cls):
        app.feed(CONTENT)
        app._on_remote_command(CMD_RETRAIN, {})
        app._on_remote_command(CMD_RETRAIN, {})
        assert worker_cls.call_count == 1

    def test_progress_text(self, app):
        app._on_retrain_progress("extracting", 2, 5)
        assert app._training.text == "Training: extracting features 40%"

    def test_success_swaps_model_and_reports_auc(self, app, worker_cls):
        app.feed(CONTENT)
        app._on_remote_command(CMD_RETRAIN, {})
        result = SimpleNamespace(model_path="models/new.joblib", cv_auc_mean=0.97)

        app._on_retrain_finished(result)

        app._load_model.assert_called_once_with("models/new.joblib")
        app._store.set_setting.assert_called_once_with("active_model_path", "models/new.joblib")
        assert app._training.state == TRAINING_DONE
        assert app._training.text == "New model active: AUC 0.970 (was 0.950)"
        assert app._train_worker is None

    def test_failure_keeps_current_model(self, app, worker_cls):
        app.feed(CONTENT)
        app._on_remote_command(CMD_RETRAIN, {})
        app._on_retrain_failed("not enough frames")
        app._load_model.assert_not_called()
        assert app._training.state == TRAINING_FAILED
        assert "not enough frames" in app._training.text
        assert app._train_worker is None

    def test_unknown_previous_auc(self, app):
        app._store.get_training_runs.return_value = []
        app._on_retrain_finished(SimpleNamespace(model_path="m.joblib", cv_auc_mean=0.9))
        assert app._training.text == "New model active: AUC 0.900"


class TestDescribeModel:
    def test_name_and_auc(self, app):
        assert app._describe_model() == "old \u00b7 AUC 0.950"

    def test_name_only_when_auc_unknown(self, app):
        app._store.get_training_runs.return_value = []
        assert app._describe_model() == "old"
