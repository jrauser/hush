"""Integration tests for the desktop live grid: freezing and sticky selection.

Builds a real HushApp on Qt's offscreen platform, with the extension server
stubbed out and the shared fake pipeline standing in for a model.
"""

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QKeyEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from hush.server import FrameData  # noqa: E402
from hush.v2app import MODE_BULK, MODE_LIVE, HushApp  # noqa: E402
from tests.fakes import make_fake_pipeline, make_jpeg_bytes  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _args(tmp_path, history_size=150):
    return SimpleNamespace(
        model=str(tmp_path / "no_model.joblib"), db=":memory:", port=0,
        interval=2.0, bulk_interval=7, mute_delay=2, unmute_delay=3,
        history_size=history_size, screenshot_dir=str(tmp_path / "shots"),
        remote_port=0, models_dir=str(tmp_path / "models"), sandbox_dir=None,
    )


@pytest.fixture
def make_app(qapp, tmp_path):
    apps = []

    def make(history_size=150):
        with patch("hush.v2app.HushServer"):
            app = HushApp(_args(tmp_path, history_size))
        pipeline = make_fake_pipeline()
        pipeline.screenshot_dir = str(tmp_path / "shots")
        os.makedirs(pipeline.screenshot_dir, exist_ok=True)
        app._pipeline = pipeline
        app._mode = MODE_LIVE
        apps.append(app)
        return app

    yield make
    for app in apps:
        app.close()


def _feed(app, n):
    for _ in range(n):
        app._on_frame_live(FrameData(image_bytes=make_jpeg_bytes(), timestamp="", tab_url=""))


def _press(app, key, text=""):
    app.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text))


def _newest(app):
    return app._history[-1]


class TestFrozenDisplay:
    def test_selecting_freezes_the_grid(self, make_app):
        app = make_app()
        _feed(app, 5)
        shown = app._visible_items()
        app._on_thumb_clicked(0, False)

        _feed(app, 3)

        assert app._visible_items() == shown
        assert app._paused_label.isVisibleTo(app)
        assert "3 new frames" in app._paused_label.text()

    def test_esc_clears_and_resumes(self, make_app):
        app = make_app()
        _feed(app, 5)
        app._on_thumb_clicked(0, False)
        _feed(app, 3)

        _press(app, Qt.Key.Key_Escape)

        assert app._sel.count() == 0
        assert app._visible_items()[0] is _newest(app)
        assert not app._paused_label.isVisibleTo(app)

    def test_monitoring_continues_while_frozen(self, make_app):
        app = make_app()
        _feed(app, 2)
        app._on_thumb_clicked(0, False)
        _feed(app, 4)
        assert len(app._history) == 6
        assert app._live_frame_count == 6

    def test_thaws_before_a_shown_frame_ages_out(self, make_app):
        app = make_app(history_size=6)
        _feed(app, 6)
        app._on_thumb_clicked(5, False)  # the oldest frame

        _feed(app, 1)  # evicts that frame

        assert app._sel.count() == 0
        assert not app._live_display.frozen


class TestStickySelection:
    def test_relabel_keeps_selection_after_file_moves(self, make_app):
        app = make_app()
        _feed(app, 3)
        frame = app._visible_items()[0]
        app._on_thumb_clicked(0, False)

        _press(app, Qt.Key.Key_C, "c")

        assert frame.user_label == "content"
        assert frame.path.startswith(app._pipeline.screenshot_dir)  # it moved
        assert app._sel.is_selected(frame.frame_id)
        assert app._live_display.frozen

    def test_ctrl_z_undoes_a_desktop_relabel(self, make_app):
        app = make_app()
        _feed(app, 3)
        frame = app._visible_items()[0]
        app._on_thumb_clicked(0, False)
        _press(app, Qt.Key.Key_A, "a")

        app._undo()

        assert not frame.relabeled
        assert app._last_correction is None


def _add_saved_frames(app, tmp_path, n):
    """Unlabeled frames on disk and in the DB (Training Data drops rows without files)."""
    for i in range(n):
        path = tmp_path / f"f{i}.jpg"
        path.write_bytes(make_jpeg_bytes())
        app._store.add_screenshot(str(path), f"2026-01-01T00:00:0{i}")


class TestTrainingDataSelection:
    def test_relabel_drops_frames_the_filter_hides(self, make_app, tmp_path):
        app = make_app()
        app._mode = MODE_BULK
        _add_saved_frames(app, tmp_path, 3)
        app._filter_combo.setCurrentText("Unlabeled")
        app._reload_bulk_data()
        app._on_thumb_clicked(0, False)
        app._on_thumb_clicked(1, False)
        assert app._sel.count() == 2

        app._relabel_selected("ad")

        assert app._sel.count() == 0  # both relabeled frames left the view
        assert len(app._visible_keys()) == 1

    def test_relabel_keeps_frames_still_shown(self, make_app, tmp_path):
        app = make_app()
        app._mode = MODE_BULK
        _add_saved_frames(app, tmp_path, 3)
        app._filter_combo.setCurrentText("All")
        app._reload_bulk_data()
        app._on_thumb_clicked(0, False)
        assert app._sel.count() == 1

        app._relabel_selected("ad")

        assert app._sel.count() == 1


# ── Monitor controls bar (08 Phase 2) ─────────────────────────────────────────

import numpy as np  # noqa: E402

AD_PROBS = [0.95, 0.03, 0.02]
CONTENT_PROBS = [0.03, 0.95, 0.02]


def _feed_probs(app, probs, n):
    app._pipeline._clf.predict_proba.return_value = np.array([probs])
    _feed(app, n)


class TestControlsBar:
    def test_visible_only_in_monitor_mode(self, make_app):
        app = make_app()
        app._update_status()
        assert app._live_controls.isVisibleTo(app)
        app._mode = MODE_BULK
        app._update_status()
        assert not app._live_controls.isVisibleTo(app)

    def test_wrong_mute_enabled_only_with_an_uncorrected_mute(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, 3)
        assert not app._wrong_mute_btn.isEnabled()
        _feed_probs(app, AD_PROBS, 2)  # Hush mutes
        assert app._wrong_mute_btn.isEnabled()

    def test_w_key_fixes_wrong_mute(self, make_app):
        app = make_app()
        _feed_probs(app, AD_PROBS, 2)
        _press(app, Qt.Key.Key_W, "w")
        assert app._last_correction.label == "content"
        app._server.unmute.assert_called()
        assert not app._wrong_mute_btn.isEnabled()

    def test_m_key_starts_then_ends_a_missed_ad(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, 10)
        _press(app, Qt.Key.Key_M, "m")
        assert app._missed_ad is not None and app._missed_ad.is_open
        assert app._missed_ad_btn.text() == "Ad over (M)"
        app._server.mute.assert_called_once()

        _press(app, Qt.Key.Key_M, "m")

        assert not app._missed_ad.is_open
        app._server.unmute.assert_called_once()
        assert app._missed_ad_btn.text() == "Missed ad (M)"
        assert not app._missed_ad_btn.isEnabled()  # range awaits marking

    def test_retrain_button_disabled_while_training(self, make_app):
        app = make_app()
        _feed(app, 1)
        with patch("hush.v2app.TrainWorker"):
            app._retrain_btn.click()
        assert not app._retrain_btn.isEnabled()
        app._on_retrain_failed("boom")
        assert app._retrain_btn.isEnabled()

    def test_corrections_ignored_outside_monitor_mode(self, make_app):
        app = make_app()
        _feed_probs(app, AD_PROBS, 2)
        app._mode = MODE_BULK
        assert app._run_correction(app._fix_wrong_mute) is False
        assert app._last_correction is None


class TestStatusBarFeedback:
    def test_reports_last_correction(self, make_app):
        app = make_app()
        _feed(app, 3)
        app._on_thumb_clicked(0, False)
        _press(app, Qt.Key.Key_A, "a")
        assert "Marked 1 frame as ad" in app._statusbar.currentMessage()
        assert "Ctrl+Z to undo" in app._statusbar.currentMessage()

    def test_reports_training_progress(self, make_app):
        app = make_app()
        _feed(app, 1)
        with patch("hush.v2app.TrainWorker"):
            app._run_correction(app._retrain)
        app._on_retrain_progress("extracting", 1, 4)
        app._update_status()
        assert "Training: extracting features 25%" in app._statusbar.currentMessage()
