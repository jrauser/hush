"""Tests for HushApp's side of the phone remote: dispatch, retrain, the model summary.

What each correction does is tested on MonitorSession directly
(test_monitor_session.py); here a real HushApp, with the extension server
patched out and the shared fake pipeline, checks the commands reach the
session and the window refreshes.
"""

import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from hush.remote_server import (  # noqa: E402
    CMD_MISSED_AD_START, CMD_RELABEL, CMD_RETRAIN, CMD_UNDO, CMD_WRONG_MUTE,
    TRAINING_DONE, TRAINING_FAILED, TRAINING_RUNNING,
)
from hush.v2app import HushApp  # noqa: E402
from tests.fakes import make_fake_pipeline, make_jpeg_bytes  # noqa: E402

AD = [0.95, 0.03, 0.02]
CONTENT = [0.03, 0.95, 0.02]
OLD_MODEL = "models/old.joblib"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _record_run(store, model_path, auc):
    store.record_training_run(
        model_path=model_path, n_folds=5, cv_accuracy_mean=0.9, cv_accuracy_std=0.01,
        cv_f1_mean=0.9, cv_auc_mean=auc, cv_auc_std=0.01,
        confusion_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], n_ad=1, n_not_ad=2,
        classifier_type="HistGradientBoosting", feature_extractor="clip", notes="",
    )


@pytest.fixture
def app(qapp, tmp_path):
    args = SimpleNamespace(
        model=str(tmp_path / "none.joblib"), db=":memory:", port=0, interval=2.0,
        bulk_interval=7, mute_delay=2, unmute_delay=3, history_size=150,
        screenshot_dir=str(tmp_path / "shots"), remote_port=0,
        models_dir=str(tmp_path / "models"), sandbox_dir=None, no_model=False,
    )
    with patch("hush.v2app.HushServer"):
        app = HushApp(args)
    pipeline = make_fake_pipeline(mute_delay=2, unmute_delay=3)
    pipeline.store = app._store  # one database, as in the real app
    app._session.pipeline = pipeline
    app._set_bulk_capture(False)  # as when Hush starts with a model
    app._model_path = OLD_MODEL
    _record_run(app._store, OLD_MODEL, 0.95)
    app._load_model = MagicMock()
    yield app
    app.close()


def _feed(app, *probs_per_frame):
    for probs in probs_per_frame:
        app._session.pipeline._clf.predict_proba.return_value = np.array([probs])
        app._session.process_frame(make_jpeg_bytes(), "")
    return list(app._session.history)


class TestDispatch:
    def test_wrong_mute_reaches_the_session(self, app):
        frames = _feed(app, AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert all(f.user_label == "content" for f in frames)

    def test_relabel_passes_its_arguments(self, app):
        frames = _feed(app, CONTENT)
        app._on_remote_command(CMD_RELABEL, {"frame_id": frames[0].frame_id, "label": "ad"})
        assert frames[0].user_label == "ad"

    def test_refreshes_the_window_after_a_command(self, app):
        _feed(app, CONTENT)
        with patch.object(app, "_render_grid") as render, \
                patch.object(app, "_update_status") as status:
            app._on_remote_command(CMD_UNDO, {})
        render.assert_called_once()
        status.assert_called_once()

    def test_a_missed_ad_from_the_phone_is_selected_on_the_desktop(self, app):
        _feed(app, *[CONTENT] * 10)
        app._on_remote_command(CMD_MISSED_AD_START, {})
        assert app._sel.selected == {f.frame_id for f in app._session.missed_ad.frames(
            app._session.history)}

    def test_ignored_without_a_model(self, app):
        _feed(app, AD, AD)
        app._session.pipeline = None
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert app._session.last_correction is None

    def test_unknown_command_ignored(self, app):
        with patch.object(app, "_render_grid") as render:
            app._on_remote_command("explode", {})
        render.assert_not_called()


@pytest.fixture
def worker_cls():
    with patch("hush.v2app.TrainWorker") as cls:
        yield cls


class TestRetrain:
    def test_starts_worker_with_pipeline_extractor(self, app, worker_cls):
        app._on_remote_command(CMD_RETRAIN, {})
        worker_cls.assert_called_once()
        assert worker_cls.call_args.kwargs["extractor_name"] == "clip"
        worker_cls.return_value.start.assert_called_once()
        assert app._training.state == TRAINING_RUNNING

    def test_saves_the_model_in_the_apps_models_dir(self, app, worker_cls):
        app.args.models_dir = "/somewhere/models"
        app._on_remote_command(CMD_RETRAIN, {})
        model_out = worker_cls.call_args.kwargs["model_out"]
        assert os.path.dirname(model_out) == "/somewhere/models"

    def test_second_request_while_running_ignored(self, app, worker_cls):
        app._on_remote_command(CMD_RETRAIN, {})
        app._on_remote_command(CMD_RETRAIN, {})
        assert worker_cls.call_count == 1

    def test_progress_text(self, app):
        app._on_retrain_progress("extracting", 2, 5)
        assert app._training.text == "Training: extracting features 40%"

    def test_success_swaps_model_and_reports_auc(self, app, worker_cls):
        app._on_remote_command(CMD_RETRAIN, {})
        result = SimpleNamespace(model_path="models/new.joblib", cv_auc_mean=0.97)

        app._on_retrain_finished(result)

        app._load_model.assert_called_once_with("models/new.joblib")
        assert app._store.get_setting("active_model_path") == "models/new.joblib"
        assert app._training.state == TRAINING_DONE
        assert app._training.text == "New model active: AUC 0.970 (was 0.950)"
        assert app._train_worker is None

    def test_failure_keeps_current_model(self, app, worker_cls):
        app._on_remote_command(CMD_RETRAIN, {})
        app._on_retrain_failed("not enough frames")
        app._load_model.assert_not_called()
        assert app._training.state == TRAINING_FAILED
        assert "not enough frames" in app._training.text
        assert app._train_worker is None

    def test_unknown_previous_auc(self, app):
        app._model_path = "models/unknown.joblib"
        app._on_retrain_finished(SimpleNamespace(model_path="m.joblib", cv_auc_mean=0.9))
        assert app._training.text == "New model active: AUC 0.900"


class TestDescribeModel:
    def test_name_and_auc(self, app):
        assert app._describe_model() == "old · AUC 0.950"

    def test_name_only_when_auc_unknown(self, app):
        app._model_path = "models/unknown.joblib"
        assert app._describe_model() == "unknown"
