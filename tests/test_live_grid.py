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
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

from hush.server import FrameData  # noqa: E402
from hush.v2app import MODE_BULK, MODE_LIVE, SELECTION_COLOR, FrameThumb, HushApp  # noqa: E402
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
        assert app._paused_label.text() == HELD_GRID_TEXT
        assert "3 new frames" in app._live_strip.count_label.text()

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


class TestMonitorRelabel:
    def test_relabel_releases_the_selection_and_resumes(self, make_app):
        app = make_app()
        _feed(app, 3)
        frame = app._visible_items()[0]
        app._on_thumb_clicked(0, False)
        assert app._live_display.frozen

        _press(app, Qt.Key.Key_C, "c")

        assert frame.user_label == "content"
        assert frame.path.startswith(app._pipeline.screenshot_dir)  # it moved
        assert app._sel.count() == 0
        assert not app._live_display.frozen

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
        assert app._missed_ad_btn.text() == "Mark as ad (A)"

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


# ── Missed-ad bracketing in the grid (08 Phase 3) ─────────────────────────────

from hush.corrections import EDGE_START  # noqa: E402
from hush.remote_server import CMD_MISSED_AD_NUDGE  # noqa: E402
from hush.monitor_bar import (  # noqa: E402
    ALREADY_MUTED_TOOLTIP, HELD_GRID_TEXT, MISSED_AD_OVER_TEXT, MISSED_AD_PLAYING_TEXT,
    MUTE_OVERRIDE_TEXT, UNMUTE_OVERRIDE_TEXT, WRONG_MUTE_OVERRIDE_TEXT,
)
from hush.v2app import LIVE_DISPLAY_SIZE, MISSED_AD_CONTEXT_FRAMES  # noqa: E402

N_CONTENT = 12


def _bracketing_app(make_app):
    """Content frames, then M: the guessed range is open and selected."""
    app = make_app()
    _feed_probs(app, CONTENT_PROBS, N_CONTENT)
    _press(app, Qt.Key.Key_M, "m")
    return app


def _range_ids(app):
    return {f.frame_id for f in app._missed_ad.frames(app._history)}


def _ad_over_app(make_app, n_ad=5):
    """A missed ad that played for `n_ad` frames, then Ad over."""
    app = _bracketing_app(make_app)
    _feed_probs(app, CONTENT_PROBS, n_ad)  # the model keeps missing it
    _press(app, Qt.Key.Key_M, "m")
    return app


class TestBracketingWhileTheAdPlays:
    def test_m_selects_the_guessed_range_and_the_grid_keeps_running(self, make_app):
        app = _bracketing_app(make_app)
        assert app._sel.selected == _range_ids(app)
        assert app._sel.count() > 1
        assert not app._live_display.frozen
        assert app._paused_label.text() == MISSED_AD_PLAYING_TEXT

    def test_new_frames_join_the_range(self, make_app):
        app = _bracketing_app(make_app)
        n = app._sel.count()

        _feed_probs(app, CONTENT_PROBS, 3)

        assert app._sel.count() == n + 3
        assert app._sel.selected == _range_ids(app)
        assert app._history[-1].frame_id in app._sel.selected
        assert not app._live_display.frozen

    def test_a_click_moves_the_start_and_the_end_keeps_following(self, make_app):
        app = _bracketing_app(make_app)
        n = app._sel.count()
        start_before = app._missed_ad.bounds(app._history)[0]

        app._on_thumb_clicked(n, True)  # the frame just before the range; shift is ignored
        _feed_probs(app, CONTENT_PROBS, 1)

        assert app._missed_ad.bounds(app._history)[0] == start_before - 1
        assert app._missed_ad.is_open
        assert app._sel.count() == n + 2
        assert not app._live_display.frozen

    def test_a_phone_nudge_updates_the_selection(self, make_app):
        app = _bracketing_app(make_app)
        n = app._sel.count()

        app._on_remote_command(CMD_MISSED_AD_NUDGE, {"edge": EDGE_START, "delta": -2})

        assert app._sel.count() == n + 2
        assert app._sel.selected == _range_ids(app)

    def test_esc_cancels_unmutes_and_labels_nothing(self, make_app):
        app = _bracketing_app(make_app)
        app._server.mute.assert_called_once()

        _press(app, Qt.Key.Key_Escape)

        assert app._missed_ad is None
        app._server.unmute.assert_called_once()
        assert app._sel.count() == 0
        assert not app._paused_label.isVisible()
        assert not any(f.user_label for f in app._history)


class TestBracketingAfterAdOver:
    def test_ad_over_unmutes_and_holds_the_grid_still(self, make_app):
        app = _ad_over_app(make_app)
        app._server.unmute.assert_called_once()
        assert app._live_display.frozen
        assert app._sel.selected == _range_ids(app)
        n = len(_range_ids(app))
        assert app._paused_label.text() == MISSED_AD_OVER_TEXT.format(n_frames=f"{n} frames")

    def test_a_long_ad_is_shown_whole_with_frames_before_it(self, make_app):
        app = _ad_over_app(make_app, n_ad=LIVE_DISPLAY_SIZE + 10)
        shown = app._visible_items()
        assert len(shown) > LIVE_DISPLAY_SIZE
        assert _range_ids(app) <= {f.frame_id for f in shown}
        assert len(shown) == len(_range_ids(app)) + MISSED_AD_CONTEXT_FRAMES
        assert app._sel.selected == _range_ids(app)

    def test_a_click_near_the_start_trims_it(self, make_app):
        app = _ad_over_app(make_app)
        start, end = app._missed_ad.bounds(app._history)
        shown = app._visible_items()  # newest first
        second = next(i for i, f in enumerate(shown) if f is app._history[start + 1])

        app._on_thumb_clicked(second, False)

        assert app._missed_ad.bounds(app._history) == (start + 1, end)
        assert app._sel.selected == _range_ids(app)
        assert app._live_display.frozen

    def test_a_marks_the_range_releases_the_grid_and_logs(self, make_app, caplog):
        app = _ad_over_app(make_app)
        marked = _range_ids(app)

        with caplog.at_level("INFO"):
            _press(app, Qt.Key.Key_A, "a")

        assert app._missed_ad is None
        assert {f.frame_id for f in app._history if f.user_label == "ad"} == marked
        assert app._sel.count() == 0
        assert not app._live_display.frozen
        assert "Missed ad marked" in caplog.text

    def test_c_relabels_the_selection_then_cancels(self, make_app):
        app = _ad_over_app(make_app)
        selected = set(app._sel.selected)

        _press(app, Qt.Key.Key_C, "c")

        assert app._missed_ad is None
        assert {f.frame_id for f in app._history if f.user_label == "content"} == selected
        assert app._sel.count() == 0
        assert app._last_correction.label == "content"

    def test_a_phone_cancel_releases_the_grid(self, make_app):
        app = _ad_over_app(make_app)

        app._run_correction(app._cancel_missed_ad)

        assert app._sel.count() == 0
        assert not app._live_display.frozen


# ── Selection look ────────────────────────────────────────────────────────────

class TestSelectionLook:
    def _thumb(self, make_app, selected):
        app = make_app()
        _feed(app, 1)
        return FrameThumb(app._history[-1], idx=0, selected=selected)

    def _badge(self, thumb):
        return thumb.findChild(QLabel, "selection_badge")

    def test_selected_frame_gets_a_badge_and_a_blue_ring(self, make_app):
        thumb = self._thumb(make_app, selected=True)
        assert self._badge(thumb) is not None
        assert SELECTION_COLOR in thumb.styleSheet()

    def test_unselected_frame_has_neither(self, make_app):
        thumb = self._thumb(make_app, selected=False)
        assert self._badge(thumb) is None
        assert SELECTION_COLOR not in thumb.styleSheet()

    def test_selection_keeps_the_prediction_color(self, make_app):
        selected, plain = (self._thumb(make_app, s) for s in (True, False))
        caption = [t.findChild(QLabel, "caption").styleSheet() for t in (selected, plain)]
        assert caption[0] == caption[1]


# ── Live strip (08 Phase 4) ───────────────────────────────────────────────────

class TestLiveStrip:
    def _held_app(self, make_app):
        app = make_app()
        app._live_strip.resize(1200, app._live_strip.height())  # room for a dozen frames
        _feed(app, 5)
        app._on_thumb_clicked(0, False)
        return app

    def test_its_row_is_reserved_but_empty_while_the_grid_runs(self, make_app):
        app = make_app()
        _feed(app, 5)
        assert app._live_strip.isVisibleTo(app)
        assert app._live_strip.thumbs == []
        assert app._live_strip.count_label.text() == ""

    def test_waits_for_the_first_new_frame(self, make_app):
        app = self._held_app(make_app)
        assert app._live_strip.thumbs == []
        assert "no new frames yet" in app._live_strip.count_label.text()

    def test_shows_new_frames_newest_first(self, make_app):
        app = self._held_app(make_app)
        _feed(app, 3)
        strip = app._live_strip
        assert len(strip.thumbs) == 3
        assert "3 new frames" in strip.count_label.text()
        assert strip._shown == tuple(id(f) for f in reversed(list(app._history)[-3:]))

    def test_drops_the_oldest_when_full_but_counts_them_all(self, make_app):
        app = self._held_app(make_app)
        capacity = app._live_strip.capacity()
        _feed(app, capacity + 5)
        assert len(app._live_strip.thumbs) == capacity
        assert f"{capacity + 5} new frames" in app._live_strip.count_label.text()

    def test_empties_when_the_grid_is_released(self, make_app):
        app = self._held_app(make_app)
        _feed(app, 2)
        _press(app, Qt.Key.Key_Escape)
        assert app._live_strip.thumbs == []
        assert app._live_strip.count_label.text() == ""

    def test_never_widens_the_window(self, make_app):
        app = make_app()
        app.resize(1200, 800)
        app.show()
        _feed(app, 5)
        app._on_thumb_clicked(0, False)
        _feed(app, 30)  # no event loop between frames, so nothing deleteLater'd is gone yet
        strip_labels = [w for w in app._live_strip.findChildren(QLabel)
                        if w is not app._live_strip.count_label]
        assert len(strip_labels) == len(app._live_strip.thumbs)  # old ones don't pile up
        QApplication.processEvents()
        assert app.width() == 1200
        assert 0 < len(app._live_strip.thumbs) == app._live_strip.capacity() < 30

    def test_hidden_outside_monitor_mode(self, make_app):
        app = make_app()
        app._mode = MODE_BULK
        app._update_live_controls()
        assert not app._live_strip.isVisibleTo(app)


# ── A bar that changes with each step (08 Phase 4) ────────────────────────────

def _bar(app):
    """The bar's visible buttons, left to right, and whether Retrain is enabled."""
    buttons = [app._missed_ad_btn, app._wrong_mute_btn, app._escape_btn]
    return [b.text() for b in buttons if b.isVisibleTo(app)], app._retrain_btn.isEnabled()


class TestBarSteps:
    def test_normal(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, 3)
        assert _bar(app) == (["Missed ad (M)", "Wrong mute (W)"], True)

    def test_frames_selected_offers_resume(self, make_app):
        app = make_app()
        _feed(app, 3)
        app._on_thumb_clicked(0, False)
        assert _bar(app) == (["Missed ad (M)", "Wrong mute (W)", "Resume (Esc)"], True)

    def test_resume_button_releases_the_grid(self, make_app):
        app = make_app()
        _feed(app, 3)
        app._on_thumb_clicked(0, False)
        app._escape_btn.click()
        assert app._sel.count() == 0
        assert not app._live_display.frozen
        assert not app._escape_btn.isVisibleTo(app)

    def test_ad_playing(self, make_app):
        app = _bracketing_app(make_app)
        assert _bar(app) == (["Ad over (M)", "Cancel (Esc)"], False)

    def test_after_ad_over(self, make_app):
        app = _ad_over_app(make_app)
        assert _bar(app) == (["Mark as ad (A)", "Cancel (Esc)"], False)

    def test_the_first_button_steps_through_the_flow(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, N_CONTENT)
        app._missed_ad_btn.click()  # Missed ad
        assert app._missed_ad_playing()
        app._missed_ad_btn.click()  # Ad over
        assert app._missed_ad is not None and not app._missed_ad_playing()
        marked = _range_ids(app)
        app._missed_ad_btn.click()  # Mark as ad
        assert app._missed_ad is None
        assert {f.frame_id for f in app._history if f.user_label == "ad"} == marked
        assert _bar(app) == (["Missed ad (M)", "Wrong mute (W)"], True)

    def test_cancel_button_drops_the_missed_ad(self, make_app):
        app = _ad_over_app(make_app)
        app._escape_btn.click()
        assert app._missed_ad is None
        assert not any(f.user_label for f in app._history)
        assert _bar(app) == (["Missed ad (M)", "Wrong mute (W)"], True)


class TestNoMissedAdWhileMuted:
    def _muted_app(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, 5)
        _feed_probs(app, AD_PROBS, 2)  # Hush mutes on its own
        assert app._pipeline.fsm.muted
        return app

    def test_button_is_disabled_and_says_why(self, make_app):
        app = self._muted_app(make_app)
        assert not app._missed_ad_btn.isEnabled()
        assert app._missed_ad_btn.toolTip() == ALREADY_MUTED_TOOLTIP

    def test_m_key_does_nothing(self, make_app):
        app = self._muted_app(make_app)
        _press(app, Qt.Key.Key_M, "m")
        assert app._missed_ad is None
        assert app._sel.count() == 0

    def test_enabled_again_once_hush_unmutes(self, make_app):
        app = self._muted_app(make_app)
        _feed_probs(app, CONTENT_PROBS, 3)
        assert not app._pipeline.fsm.muted
        assert app._missed_ad_btn.isEnabled()

    def test_a_missed_ad_under_way_can_still_be_finished(self, make_app):
        app = _bracketing_app(make_app)
        _feed_probs(app, AD_PROBS, 3)  # the model catches on partway through
        assert app._missed_ad_btn.text() == "Ad over (M)"
        assert app._missed_ad_btn.isEnabled()
        _press(app, Qt.Key.Key_M, "m")
        assert app._missed_ad_btn.text() == "Mark as ad (A)"
        assert app._missed_ad_btn.isEnabled()


class TestWrongMuteHold:
    def test_the_end_of_a_hold_is_logged(self, make_app, caplog):
        app = make_app()
        _feed_probs(app, AD_PROBS, 2)  # Hush mutes
        _press(app, Qt.Key.Key_W, "w")
        content_run = app._pipeline.fsm.hold.content_run
        with caplog.at_level("INFO"):
            _feed_probs(app, AD_PROBS, 3)
            _feed_probs(app, CONTENT_PROBS, content_run)
        assert app._pipeline.fsm.hold is None
        assert "Wrong-mute override ended by steady content" in caplog.text
        assert "longest ad run ignored 3" in caplog.text


class TestWrongMuteOverrideControls:
    def _overridden_app(self, make_app):
        app = make_app()  # 2 s frames
        _feed_probs(app, AD_PROBS, 2)
        _press(app, Qt.Key.Key_W, "w")
        return app

    def test_notice_says_how_long(self, make_app):
        app = self._overridden_app(make_app)
        run = app._pipeline.fsm.hold.content_run
        assert app._paused_label.text() == WRONG_MUTE_OVERRIDE_TEXT.format(seconds=run * 2)
        _feed_probs(app, CONTENT_PROBS, 3)
        assert app._paused_label.text() == WRONG_MUTE_OVERRIDE_TEXT.format(seconds=(run - 3) * 2)

    def test_cancel_button_shows_only_during_the_override(self, make_app):
        app = make_app()
        _feed_probs(app, AD_PROBS, 2)
        assert not app._cancel_override_btn.isVisibleTo(app)
        _press(app, Qt.Key.Key_W, "w")
        assert app._cancel_override_btn.isVisibleTo(app)

    def test_cancel_ends_it_logs_and_mutes_on_ads_again(self, make_app, caplog):
        app = self._overridden_app(make_app)
        with caplog.at_level("INFO"):
            app._cancel_override_btn.click()
        assert app._pipeline.fsm.hold is None
        assert not app._cancel_override_btn.isVisibleTo(app)
        assert not app._paused_label.isVisibleTo(app)
        assert "Wrong-mute override ended by the user" in caplog.text
        _feed_probs(app, AD_PROBS, 2)
        assert app._pipeline.fsm.muted


class TestEveryOverrideIsShown:
    def test_after_a_missed_ad_during_a_wrong_mute_override(self, make_app, caplog):
        """The stuck state: Wrong mute, then Missed ad, Ad over and mark, with ads predicted."""
        app = make_app()
        _feed_probs(app, AD_PROBS, 2)
        _press(app, Qt.Key.Key_W, "w")
        _feed_probs(app, CONTENT_PROBS, 2)
        with caplog.at_level("INFO"):
            _press(app, Qt.Key.Key_M, "m")  # allowed: a real ad can follow a bio
            _feed_probs(app, AD_PROBS, 2)
        assert "Wrong-mute override ended by a manual mute" in caplog.text
        _press(app, Qt.Key.Key_M, "m")  # Ad over
        _press(app, Qt.Key.Key_A, "a")  # mark
        _feed_probs(app, AD_PROBS, 5)  # the model still says ad

        assert app._live_status_key() == "OVERRIDE"
        assert app._paused_label.isVisibleTo(app)
        assert app._paused_label.text() == UNMUTE_OVERRIDE_TEXT.format(seconds=3 * 2)
        assert app._cancel_override_btn.isVisibleTo(app)

        app._cancel_override_btn.click()
        assert app._live_status_key() != "OVERRIDE"
        _feed_probs(app, AD_PROBS, 2)
        assert app._pipeline.fsm.muted

    def test_a_manual_mute_explains_itself_without_cancel(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, 2)
        app._on_override(True)  # muted by hand in the browser
        _feed_probs(app, CONTENT_PROBS, 1)
        assert app._paused_label.text() == MUTE_OVERRIDE_TEXT
        assert not app._cancel_override_btn.isVisibleTo(app)

    def test_missed_ad_stays_available_during_an_override(self, make_app):
        app = make_app()
        _feed_probs(app, AD_PROBS, 2)
        _press(app, Qt.Key.Key_W, "w")
        assert app._missed_ad_btn.isEnabled()
