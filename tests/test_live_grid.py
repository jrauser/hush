"""Integration tests for the desktop live grid: freezing and sticky selection.

Builds a real HushApp on Qt's offscreen platform, with the extension server
stubbed out and the shared fake pipeline standing in for a model.
"""

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QKeyEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFrame, QLabel, QMenu  # noqa: E402

from hush.server import FrameData  # noqa: E402
from hush.grid_widgets import FADE_S, SELECTION_COLOR, TAG_LABELED, TAG_SAVED, FrameThumb  # noqa: E402
from hush.toggle_switch import ToggleSwitch  # noqa: E402
from hush.v2app import HushApp  # noqa: E402
from tests.fakes import make_fake_pipeline, make_jpeg_bytes  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _args(tmp_path, history_size=150):
    return SimpleNamespace(
        model=str(tmp_path / "no_model.joblib"), db=":memory:", port=0,
        interval=2.0, bulk_interval=7, mute_delay=2, unmute_delay=3,
        history_size=history_size, screenshot_dir=str(tmp_path / "shots"),
        remote_port=0, models_dir=str(tmp_path / "models"), sandbox_dir=None, no_model=False,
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
        app._session.pipeline = pipeline
        app._set_bulk_capture(False)  # as when Hush starts with a model
        apps.append(app)
        return app

    yield make
    for app in apps:
        app.close()


def _feed(app, n):
    for _ in range(n):
        app._on_frame_received(FrameData(image_bytes=make_jpeg_bytes(), timestamp="", tab_url=""))


def _press(app, key, text=""):
    app.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text))


def _newest(app):
    return app._session.history[-1]


class TestFrozenDisplay:
    def test_selecting_freezes_the_grid(self, make_app):
        app = make_app()
        _feed(app, 5)
        shown = app._visible_items()
        app._on_thumb_clicked(0, False)

        _feed(app, 3)

        assert app._visible_items() == shown
        assert app._notice_label.isVisibleTo(app)
        assert app._notice_label.text() == HELD_GRID_TEXT
        assert "3 new frames" in app._live_strip.count_label.text()

    def test_esc_clears_and_resumes(self, make_app):
        app = make_app()
        _feed(app, 5)
        app._on_thumb_clicked(0, False)
        _feed(app, 3)

        _press(app, Qt.Key.Key_Escape)

        assert app._sel.count() == 0
        assert not app._notice_label.isVisibleTo(app)
        _finish_catch_up(app)
        assert app._visible_items()[0] is _newest(app)

    def test_monitoring_continues_while_frozen(self, make_app):
        app = make_app()
        _feed(app, 2)
        app._on_thumb_clicked(0, False)
        _feed(app, 4)
        assert len(app._session.history) == 6
        assert app._session.frame_count == 6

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
        assert frame.path.startswith(app._session.pipeline.screenshot_dir)  # it moved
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
        assert app._session.last_correction is None


# ── Monitor controls bar (08 Phase 2) ─────────────────────────────────────────

import numpy as np  # noqa: E402

AD_PROBS = [0.95, 0.03, 0.02]
CONTENT_PROBS = [0.03, 0.95, 0.02]


def _feed_probs(app, probs, n):
    app._session.pipeline._clf.predict_proba.return_value = np.array([probs])
    _feed(app, n)


class TestControlsBar:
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
        assert app._session.last_correction.label == "content"
        app._server.unmute.assert_called()
        assert not app._wrong_mute_btn.isEnabled()

    def test_m_key_starts_then_ends_a_missed_ad(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, 10)
        _press(app, Qt.Key.Key_M, "m")
        assert app._session.missed_ad is not None and app._session.missed_ad.is_open
        assert app._missed_ad_btn.text() == "Ad over (M)"
        app._server.mute.assert_called_once()

        _press(app, Qt.Key.Key_M, "m")

        assert not app._session.missed_ad.is_open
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

    def test_corrections_ignored_without_a_model(self, make_app):
        app = make_app()
        _feed_probs(app, AD_PROBS, 2)
        app._session.pipeline = None
        assert app._run_correction(app._session.fix_wrong_mute) is False
        assert app._session.last_correction is None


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
    ALREADY_MUTED_TOOLTIP, HELD_GRID_TEXT, NO_MODEL_CAPTURING_TEXT, MISSED_AD_OVER_TEXT, MISSED_AD_PLAYING_TEXT,
    MUTE_OVERRIDE_TEXT, UNMUTE_OVERRIDE_TEXT, WRONG_MUTE_OVERRIDE_TEXT,
)
from hush.v2app import (  # noqa: E402
    CATCH_UP_DURATION_MS, CATCH_UP_MAX_STEPS, LEAVING_THUMB_NAME, LIVE_DISPLAY_SIZE,
    MISSED_AD_CONTEXT_FRAMES,
)

N_CONTENT = 12


def _bracketing_app(make_app):
    """Content frames, then M: the guessed range is open and selected."""
    app = make_app()
    _feed_probs(app, CONTENT_PROBS, N_CONTENT)
    _press(app, Qt.Key.Key_M, "m")
    return app


def _range_ids(app):
    return {f.frame_id for f in app._session.missed_ad.frames(app._session.history)}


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
        assert app._notice_label.text() == MISSED_AD_PLAYING_TEXT

    def test_new_frames_join_the_range(self, make_app):
        app = _bracketing_app(make_app)
        n = app._sel.count()

        _feed_probs(app, CONTENT_PROBS, 3)

        assert app._sel.count() == n + 3
        assert app._sel.selected == _range_ids(app)
        assert app._session.history[-1].frame_id in app._sel.selected
        assert not app._live_display.frozen

    def test_a_click_moves_the_start_and_the_end_keeps_following(self, make_app):
        app = _bracketing_app(make_app)
        n = app._sel.count()
        start_before = app._session.missed_ad.bounds(app._session.history)[0]

        app._on_thumb_clicked(n, True)  # the frame just before the range; shift is ignored
        _feed_probs(app, CONTENT_PROBS, 1)

        assert app._session.missed_ad.bounds(app._session.history)[0] == start_before - 1
        assert app._session.missed_ad.is_open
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

        assert app._session.missed_ad is None
        app._server.unmute.assert_called_once()
        assert app._sel.count() == 0
        assert not app._notice_label.isVisible()
        assert not any(f.user_label for f in app._session.history)


class TestBracketingAfterAdOver:
    def test_ad_over_unmutes_and_holds_the_grid_still(self, make_app):
        app = _ad_over_app(make_app)
        app._server.unmute.assert_called_once()
        assert app._live_display.frozen
        assert app._sel.selected == _range_ids(app)
        n = len(_range_ids(app))
        assert app._notice_label.text() == MISSED_AD_OVER_TEXT.format(n_frames=f"{n} frames")

    def test_a_long_ad_is_shown_whole_with_frames_before_it(self, make_app):
        app = _ad_over_app(make_app, n_ad=LIVE_DISPLAY_SIZE + 10)
        shown = app._visible_items()
        assert len(shown) > LIVE_DISPLAY_SIZE
        assert _range_ids(app) <= {f.frame_id for f in shown}
        assert len(shown) == len(_range_ids(app)) + MISSED_AD_CONTEXT_FRAMES
        assert app._sel.selected == _range_ids(app)

    def test_a_shift_click_fixes_the_start(self, make_app):
        app = _ad_over_app(make_app)
        start, end = app._session.missed_ad.bounds(app._session.history)
        shown = app._visible_items()  # newest first
        second = next(i for i, f in enumerate(shown) if f is app._session.history[start + 1])

        app._on_thumb_clicked(second, shift=True)  # the anchor is the newest frame

        assert app._session.missed_ad.bounds(app._session.history) == (start + 1, end)
        assert app._sel.selected == _range_ids(app)
        assert app._live_display.frozen

    def test_click_then_shift_click_sets_both_ends(self, make_app):
        app = _ad_over_app(make_app)
        start, end = app._session.missed_ad.bounds(app._session.history)
        index_of = {f.frame_id: i for i, f in enumerate(app._visible_items())}
        app._on_thumb_clicked(index_of[app._session.history[end - 1].frame_id])
        app._on_thumb_clicked(index_of[app._session.history[start + 1].frame_id], shift=True)
        assert app._session.missed_ad.bounds(app._session.history) == (start + 1, end - 1)

    def test_cmd_click_acts_like_a_plain_click(self, make_app):
        app = _ad_over_app(make_app)
        start, _ = app._session.missed_ad.bounds(app._session.history)
        index_of = {f.frame_id: i for i, f in enumerate(app._visible_items())}
        app._on_thumb_clicked(index_of[app._session.history[start + 1].frame_id], toggle=True)
        assert app._session.missed_ad.bounds(app._session.history) == (start + 1, start + 1)

    def test_a_marks_the_range_releases_the_grid_and_logs(self, make_app, caplog):
        app = _ad_over_app(make_app)
        marked = _range_ids(app)

        with caplog.at_level("INFO"):
            _press(app, Qt.Key.Key_A, "a")

        assert app._session.missed_ad is None
        assert {f.frame_id for f in app._session.history if f.user_label == "ad"} == marked
        assert app._sel.count() == 0
        assert not app._live_display.frozen
        assert "Missed ad marked" in caplog.text

    def test_c_relabels_the_selection_then_cancels(self, make_app):
        app = _ad_over_app(make_app)
        selected = set(app._sel.selected)

        _press(app, Qt.Key.Key_C, "c")

        assert app._session.missed_ad is None
        assert {f.frame_id for f in app._session.history if f.user_label == "content"} == selected
        assert app._sel.count() == 0
        assert app._session.last_correction.label == "content"

    def test_a_phone_cancel_releases_the_grid(self, make_app):
        app = _ad_over_app(make_app)

        app._run_correction(app._session.cancel_missed_ad)

        assert app._sel.count() == 0
        assert not app._live_display.frozen


# ── Selection look ────────────────────────────────────────────────────────────

class TestSelectionLook:
    def _thumb(self, make_app, selected):
        app = make_app()
        _feed(app, 1)
        return FrameThumb(app._session.history[-1], idx=0, selected=selected)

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
        caption = [t.findChild(QFrame, "caption").styleSheet() for t in (selected, plain)]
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
        assert strip._shown == tuple(f.frame_id for f in reversed(list(app._session.history)[-3:]))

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
        assert "2 new frames" in app._live_strip.count_label.text()  # still draining
        _finish_catch_up(app)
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
                        if w is not app._live_strip.count_label
                        and w.objectName() != LEAVING_THUMB_NAME]
        assert len(strip_labels) == len(app._live_strip.thumbs)  # old ones don't pile up
        QApplication.processEvents()
        assert app.width() == 1200
        assert 0 < len(app._live_strip.thumbs) == app._live_strip.capacity() < 30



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
        assert app._session.missed_ad_playing
        app._missed_ad_btn.click()  # Ad over
        assert app._session.missed_ad is not None and not app._session.missed_ad_playing
        marked = _range_ids(app)
        app._missed_ad_btn.click()  # Mark as ad
        assert app._session.missed_ad is None
        assert {f.frame_id for f in app._session.history if f.user_label == "ad"} == marked
        assert _bar(app) == (["Missed ad (M)", "Wrong mute (W)"], True)

    def test_cancel_button_drops_the_missed_ad(self, make_app):
        app = _ad_over_app(make_app)
        app._escape_btn.click()
        assert app._session.missed_ad is None
        assert not any(f.user_label for f in app._session.history)
        assert _bar(app) == (["Missed ad (M)", "Wrong mute (W)"], True)


class TestNoMissedAdWhileMuted:
    def _muted_app(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, 5)
        _feed_probs(app, AD_PROBS, 2)  # Hush mutes on its own
        assert app._session.pipeline.fsm.muted
        return app

    def test_button_is_disabled_and_says_why(self, make_app):
        app = self._muted_app(make_app)
        assert not app._missed_ad_btn.isEnabled()
        assert app._missed_ad_btn.toolTip() == ALREADY_MUTED_TOOLTIP

    def test_m_key_does_nothing(self, make_app):
        app = self._muted_app(make_app)
        _press(app, Qt.Key.Key_M, "m")
        assert app._session.missed_ad is None
        assert app._sel.count() == 0

    def test_enabled_again_once_hush_unmutes(self, make_app):
        app = self._muted_app(make_app)
        _feed_probs(app, CONTENT_PROBS, 3)
        assert not app._session.pipeline.fsm.muted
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
        content_run = app._session.pipeline.fsm.hold.content_run
        with caplog.at_level("INFO"):
            _feed_probs(app, AD_PROBS, 3)
            _feed_probs(app, CONTENT_PROBS, content_run)
        assert app._session.pipeline.fsm.hold is None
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
        run = app._session.pipeline.fsm.hold.content_run
        assert app._notice_label.text() == WRONG_MUTE_OVERRIDE_TEXT.format(seconds=run * 2)
        _feed_probs(app, CONTENT_PROBS, 3)
        assert app._notice_label.text() == WRONG_MUTE_OVERRIDE_TEXT.format(seconds=(run - 3) * 2)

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
        assert app._session.pipeline.fsm.hold is None
        assert not app._cancel_override_btn.isVisibleTo(app)
        assert not app._notice_label.isVisibleTo(app)
        assert "Wrong-mute override ended by the user" in caplog.text
        _feed_probs(app, AD_PROBS, 2)
        assert app._session.pipeline.fsm.muted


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
        assert app._notice_label.isVisibleTo(app)
        assert app._notice_label.text() == UNMUTE_OVERRIDE_TEXT.format(seconds=3 * 2)
        assert app._cancel_override_btn.isVisibleTo(app)

        app._cancel_override_btn.click()
        assert app._live_status_key() != "OVERRIDE"
        _feed_probs(app, AD_PROBS, 2)
        assert app._session.pipeline.fsm.muted

    def test_a_manual_mute_explains_itself_without_cancel(self, make_app):
        app = make_app()
        _feed_probs(app, CONTENT_PROBS, 2)
        app._on_override(True)  # muted by hand in the browser
        _feed_probs(app, CONTENT_PROBS, 1)
        assert app._notice_label.text() == MUTE_OVERRIDE_TEXT
        assert not app._cancel_override_btn.isVisibleTo(app)

    def test_missed_ad_stays_available_during_an_override(self, make_app):
        app = make_app()
        _feed_probs(app, AD_PROBS, 2)
        _press(app, Qt.Key.Key_W, "w")
        assert app._missed_ad_btn.isEnabled()


def _finish_catch_up(app):
    """Run the catch-up timer's steps without waiting for it."""
    for _ in range(100):
        if not app._live_display.catching_up:
            break
        app._catch_up_step()
    assert not app._catch_up_timer.isActive()


class TestCatchUpAfterRelease:
    def _released(self, make_app, new=6):
        app = make_app()
        _feed(app, 5)
        held_newest = _newest(app)
        app._on_thumb_clicked(0, False)
        _feed(app, new)
        _press(app, Qt.Key.Key_Escape)
        return app, held_newest

    def test_starts_from_the_held_grid_not_the_newest(self, make_app):
        app, held_newest = self._released(make_app)
        assert app._visible_items()[0] is held_newest
        assert app._catch_up_timer.isActive()
        assert app._catch_up_timer.interval() == CATCH_UP_DURATION_MS // 6

    def test_each_step_moves_frames_from_the_strip_to_the_grid(self, make_app):
        app, _ = self._released(make_app)
        app._catch_up_step()
        assert "5 new frames" in app._live_strip.count_label.text()
        assert len(app._live_display.new_frames(app._session.history)) == 5
        _finish_catch_up(app)
        assert app._visible_items()[0] is _newest(app)

    def test_many_frames_take_at_most_the_max_steps(self, make_app):
        app, _ = self._released(make_app, new=50)
        steps = 0
        while app._live_display.catching_up:
            app._catch_up_step()
            steps += 1
        assert steps <= CATCH_UP_MAX_STEPS

    def test_a_click_during_catch_up_holds_what_is_on_screen(self, make_app):
        app, _ = self._released(make_app)
        app._catch_up_step()
        on_screen = app._visible_items()
        clicked = on_screen[3]
        app._on_thumb_clicked(3, False)
        assert app._visible_items() == on_screen
        assert app._sel.is_selected(clicked.frame_id)

    def test_nothing_new_means_no_catch_up(self, make_app):
        app = make_app()
        _feed(app, 5)
        app._on_thumb_clicked(0, False)
        _press(app, Qt.Key.Key_Escape)
        assert not app._live_display.catching_up
        assert not app._catch_up_timer.isActive()


# ── Fades (08 Phase 7) ─────────────────────────────────────────────────────────

def _thumb_for(app, frame):
    return next(w for w in app._grid_children
                if isinstance(w, FrameThumb) and w.result is frame)


class TestFades:
    def test_a_new_frame_fades_into_the_grid(self, make_app):
        app = make_app()
        _feed(app, 3)
        _feed(app, 1)
        assert _thumb_for(app, _newest(app)).graphicsEffect() is not None
        assert _thumb_for(app, app._session.history[0]).graphicsEffect() is None

    def test_the_first_draw_fades_nothing(self, make_app):
        app = make_app()
        _feed(app, 1)
        assert _thumb_for(app, _newest(app)).graphicsEffect() is None

    def test_a_fade_resumes_across_a_redraw(self, make_app):
        app = make_app()
        _feed(app, 2)
        _feed(app, 1)
        app._render_grid()  # rebuilds every tile mid-fade
        effect = _thumb_for(app, _newest(app)).graphicsEffect()
        assert effect is not None and effect.opacity() > 0

    def test_a_finished_fade_removes_its_effect(self, make_app):
        """A tile that kept its effect didn't move when the grid scrolled."""
        import time
        app = make_app()
        _feed(app, 2)
        _feed(app, 1)
        tile = _thumb_for(app, _newest(app))
        assert tile.graphicsEffect() is not None
        end = time.monotonic() + FADE_S + 0.2
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)
        assert tile.graphicsEffect() is None

    def test_a_fade_is_over_after_its_time(self, make_app):
        app = make_app()
        _feed(app, 2)
        _feed(app, 1)
        app._fade_started = {k: t - 1.0 for k, t in app._fade_started.items()}
        app._render_grid()
        assert _thumb_for(app, _newest(app)).graphicsEffect() is None


class TestStripTiles:
    def _held(self, make_app):
        app = make_app()
        app._live_strip.resize(1200, app._live_strip.height())
        _feed(app, 5)
        app._on_thumb_clicked(0, False)
        _feed(app, 3)
        return app

    def test_tiles_that_stay_are_reused(self, make_app):
        app = self._held(make_app)
        before = dict(app._live_strip._thumb_by_frame)
        _feed(app, 1)
        for frame_id, thumb in before.items():
            assert app._live_strip._thumb_by_frame[frame_id] is thumb

    def test_a_leaving_tile_fades_out_of_the_layout(self, make_app):
        app = self._held(make_app)
        oldest = app._live_display.strip_frames(app._session.history)[-1]
        thumb = app._live_strip._thumb_by_frame[oldest.frame_id]
        _press(app, Qt.Key.Key_Escape)
        app._catch_up_step()
        assert thumb.objectName() == LEAVING_THUMB_NAME
        assert thumb.graphicsEffect() is not None
        assert thumb not in app._live_strip.thumbs

    def test_a_frame_arriving_mid_drain_skips_the_strip(self, make_app):
        app = self._held(make_app)
        _press(app, Qt.Key.Key_Escape)
        app._catch_up_step()
        draining = list(app._live_strip._shown)
        grid_before = app._visible_items()
        _feed(app, 1)
        assert list(app._live_strip._shown) == draining  # nothing shifted
        assert app._visible_items() == grid_before       # nor in the grid
        _finish_catch_up(app)
        assert app._visible_items()[0] is _newest(app)   # it landed in its turn


# ── Click and drag (08 Phase 8) ────────────────────────────────────────────────

def _centre(widget):
    return widget.mapToGlobal(widget.rect().center())


class TestDragSelect:
    def _app(self, make_app, n=12):
        app = make_app()
        app.resize(1200, 800)
        app.show()
        _feed(app, n)
        QApplication.processEvents()
        return app

    def _thumbs(self, app):
        return sorted((w for w in app._grid_children if isinstance(w, FrameThumb)),
                      key=lambda w: w.idx)

    def test_dragging_selects_the_run_in_time_order(self, make_app):
        app = self._app(make_app)
        thumbs = self._thumbs(app)
        app._on_thumb_clicked(2)
        app._tiles.dragged(_centre(thumbs[6]))
        keys = app._visible_keys()
        assert app._sel.selected == set(keys[2:7])

    def test_the_pressed_tile_survives_the_drag(self, make_app):
        app = self._app(make_app)
        thumbs = self._thumbs(app)
        pressed = thumbs[2]
        app._on_thumb_clicked(2)
        app._tiles.dragged(_centre(thumbs[5]))
        assert pressed in app._grid_children  # updated in place, not rebuilt
        assert pressed.selected and thumbs[5].selected and not thumbs[7].selected

    def test_dragging_off_the_tiles_changes_nothing(self, make_app):
        app = self._app(make_app)
        app._on_thumb_clicked(2)
        before = set(app._sel.selected)
        app._tiles.dragged(app._grid_surface.mapToGlobal(QPoint(1, 1)))
        assert app._sel.selected == before

    def test_dragging_near_the_bottom_scrolls(self, make_app):
        app = self._app(make_app, n=LIVE_DISPLAY_SIZE)
        app.resize(700, 400)
        QApplication.processEvents()
        bar = app._scroll_area.verticalScrollBar()
        assert bar.maximum() > 0
        app._on_thumb_clicked(0)
        viewport = app._scroll_area.viewport()
        app._tiles.dragged(viewport.mapToGlobal(QPoint(10, viewport.height() - 5)))
        assert bar.value() > 0

    def test_dragging_a_missed_ad_sets_its_frames(self, make_app):
        app = _ad_over_app(make_app)
        start, end = app._session.missed_ad.bounds(app._session.history)
        index_of = {f.frame_id: i for i, f in enumerate(app._visible_items())}
        thumbs = {w.result.frame_id: w for w in app._grid_children if isinstance(w, FrameThumb)}
        app._on_thumb_clicked(index_of[app._session.history[end].frame_id])
        app._tiles.dragged(_centre(thumbs[app._session.history[start + 2].frame_id]))
        assert app._session.missed_ad.bounds(app._session.history) == (start + 2, end)
        assert app._sel.selected == _range_ids(app)


class TestDragSurvivesNewFrames:
    """A rebuild mid-drag deleted the pressed tile, which receives the drag's moves."""

    def _pressed(self, make_app, monkeypatch):
        app = make_app()
        app.resize(1200, 800)
        app.show()
        _feed(app, 12)
        QApplication.processEvents()
        # Events sent in a test don't update Qt's record of the mouse buttons.
        monkeypatch.setattr(app._tiles, "left_button_down", lambda: True)
        thumbs = sorted((w for w in app._grid_children if isinstance(w, FrameThumb)),
                        key=lambda w: w.idx)
        app._tiles.pressed(2, False, False)
        return app, thumbs

    def test_a_frame_arriving_mid_drag_keeps_the_pressed_tile(self, make_app, monkeypatch):
        app, thumbs = self._pressed(make_app, monkeypatch)
        _feed(app, 1)
        assert thumbs[2] in app._grid_children
        app._tiles.dragged(_centre(thumbs[6]))
        assert app._sel.selected == set(app._visible_keys()[2:7])

    def test_monitoring_and_the_strip_carry_on(self, make_app, monkeypatch):
        app, _ = self._pressed(make_app, monkeypatch)
        _feed(app, 2)
        assert app._session.frame_count == 14
        assert "2 new frames" in app._live_strip.count_label.text()

    def test_release_catches_the_grid_up(self, make_app, monkeypatch):
        app, thumbs = self._pressed(make_app, monkeypatch)
        _feed(app, 1)
        app._tiles.released()
        assert thumbs[2] not in app._grid_children  # rebuilt once, now
        assert not app._tiles.rebuild_pending

    def test_a_missed_release_does_not_stall_the_grid(self, make_app, monkeypatch):
        app, thumbs = self._pressed(make_app, monkeypatch)
        monkeypatch.setattr(app._tiles, "left_button_down", lambda: False)  # e.g. switched apps
        _feed(app, 1)
        assert thumbs[2] not in app._grid_children
        assert not app._tiles.pointer_down


class TestFooter:
    def _thumb(self, make_app, relabel=False):
        app = make_app()
        _feed(app, 1)
        frame = _newest(app)
        if relabel:
            app._on_thumb_clicked(0)
            _press(app, Qt.Key.Key_C, "c")
        return FrameThumb(frame, idx=0)

    def test_a_labeled_frame_says_so(self, make_app):
        thumb = self._thumb(make_app, relabel=True)
        assert thumb.findChild(QLabel, "status_tag").text() == TAG_LABELED
        assert thumb.findChild(QLabel, "caption_text").text().startswith("P(content)=")

    def test_a_bulk_captured_frame_says_saved(self, make_app):
        app = make_app()
        app._set_bulk_capture(True)
        _feed(app, 1)
        thumb = FrameThumb(_newest(app), idx=0)
        assert thumb.findChild(QLabel, "status_tag").text() == TAG_SAVED

    def test_an_unstored_frame_has_no_tag(self, make_app):
        thumb = self._thumb(make_app)
        assert thumb.findChild(QLabel, "status_tag") is None

    def test_the_footer_names_the_probability(self, make_app):
        app = make_app()
        _feed_probs(app, AD_PROBS, 1)
        thumb = FrameThumb(_newest(app), idx=0)
        assert thumb.findChild(QLabel, "caption_text").text() == "P(ad)=95%"

    def test_a_label_you_gave_shows_the_models_probability_for_it(self, make_app):
        app = make_app()
        _feed_probs(app, AD_PROBS, 1)
        app._on_thumb_clicked(0)
        _press(app, Qt.Key.Key_C, "c")
        thumb = FrameThumb(_newest(app), idx=0)
        assert thumb.findChild(QLabel, "caption_text").text() == "P(content)=3%"

    def test_the_footer_text_is_readable(self, make_app):
        thumb = self._thumb(make_app)
        assert thumb.findChild(QLabel, "caption_text").font().pointSize() >= 12


# ── Menus and the Review window (10 Phase 2) ───────────────────────────────────

class TestReviewHookup:
    def test_window_menu_opens_review_and_models(self, make_app):
        app = make_app()
        window = next(m for m in app.menuBar().findChildren(QMenu) if m.title() == "Window")
        texts = [a.text() for a in window.actions()]
        assert texts == ["Monitor", "Review", "Models"]
        next(a for a in window.actions() if a.text() == "Review").trigger()
        assert app._review is not None and app._review.isVisible()

    def test_settings_are_in_the_hush_menu(self, make_app):
        app = make_app()
        hush = next(m for m in app.menuBar().findChildren(QMenu) if m.title() == "Hush")
        assert [a.text() for a in hush.actions()] == ["Settings\u2026"]

    def test_opening_review_twice_reuses_the_window(self, make_app):
        app = make_app()
        app._open_review()
        first = app._review
        app._open_review()
        assert app._review is first

    def test_a_relabel_in_monitor_reloads_an_open_review(self, make_app):
        app = make_app()
        app._session.pipeline.store = app._store  # one database, as in the real app
        app._open_review()
        _feed(app, 2)
        app._on_thumb_clicked(0)
        _press(app, Qt.Key.Key_C, "c")
        assert len(app._review._visible_keys()) == 1  # the frame just saved by labeling it

    def test_review_learns_the_active_model(self, make_app):
        app = make_app()
        app._model_path = "models/m.joblib"
        app._open_review()
        assert app._review._model_path == "models/m.joblib"

    def test_models_is_one_window_and_not_modal(self, make_app):
        app = make_app()
        app._open_model_browser()
        first = app._models
        app._open_model_browser()
        assert app._models is first
        assert first.isVisible() and not first.isModal()
        assert app.isEnabled()


# ── Auto mute and Bulk capture (10 Phase 4) ───────────────────────────────────

def _header_switches(app):
    return app.findChildren(ToggleSwitch)


class TestSwitches:
    def test_header_and_menu_share_the_switches(self, make_app):
        app = make_app()
        app._update_status()
        monitor = next(m for m in app.menuBar().findChildren(QMenu) if m.title() == "Monitor")
        assert [a.text() for a in monitor.actions()] == ["Auto mute", "Bulk capture"]
        auto_mute, bulk = _header_switches(app)
        assert auto_mute.isChecked() and not bulk.isChecked()

    def test_clicking_a_switch_flips_the_setting_and_the_menu(self, make_app):
        app = make_app()
        _, bulk = _header_switches(app)
        bulk.click()
        assert app._session.bulk_capture and app._bulk_capture_action.isChecked()
        assert bulk.isChecked()

    def test_a_switch_follows_the_menu(self, make_app):
        app = make_app()
        auto_mute, _ = _header_switches(app)
        app._auto_mute_action.trigger()
        assert not auto_mute.isChecked()

    def test_auto_mute_switch_is_disabled_without_a_model(self, qapp, tmp_path):
        with patch("hush.v2app.HushServer"):
            app = HushApp(_args(tmp_path))
        auto_mute, bulk = _header_switches(app)
        assert not auto_mute.isEnabled() and bulk.isChecked()
        app.close()

    def test_auto_mute_off_from_the_menu(self, make_app):
        app = make_app()
        app._auto_mute_action.trigger()
        assert not app._session.auto_mute
        assert app._live_status_key() == "AUTO_MUTE_OFF"
        assert not app._missed_ad_btn.isEnabled() and not app._wrong_mute_btn.isEnabled()

    def test_the_stream_follows_the_switches(self, make_app):
        app = make_app()
        server = app._server
        server.extension.connected = True
        server.set_mode.reset_mock()
        app._bulk_capture_action.trigger()       # both on: the faster interval
        server.set_mode.assert_called_with("active", interval_sec=2.0)
        app._auto_mute_action.trigger()          # bulk alone
        server.set_mode.assert_called_with("active", interval_sec=7.0)
        app._bulk_capture_action.trigger()       # neither
        server.set_mode.assert_called_with("idle")

    def test_nothing_is_sent_while_disconnected(self, make_app):
        app = make_app()
        app._server.extension.connected = False
        app._server.set_mode.reset_mock()
        app._bulk_capture_action.trigger()
        app._server.set_mode.assert_not_called()

    def test_bulk_capture_shows_its_count(self, make_app):
        app = make_app()
        app._bulk_capture_action.trigger()
        _feed(app, 1)
        assert app._bulk_label.text() == "Bulk capturing \u00b7 1 frame"

    def test_a_saved_frame_reloads_an_open_review(self, make_app):
        app = make_app()
        app._session.pipeline.store = app._store
        app._open_review()
        app._bulk_capture_action.trigger()
        _feed(app, 1)
        assert len(app._review._visible_keys()) == 1

    def test_the_phone_toggles_auto_mute(self, make_app):
        from hush.remote_server import CMD_PAUSE
        app = make_app()
        app._on_remote_command(CMD_PAUSE, {})
        assert not app._session.auto_mute and not app._auto_mute_action.isChecked()
        app._on_remote_command(CMD_PAUSE, {})
        assert app._session.auto_mute


class TestStartingWithoutAModel:
    def _app(self, qapp, tmp_path):
        with patch("hush.v2app.HushServer"):
            return HushApp(_args(tmp_path))

    def test_bulk_capture_is_on_and_auto_mute_unavailable(self, qapp, tmp_path):
        app = self._app(qapp, tmp_path)
        assert app._session.bulk_capture and app._bulk_capture_action.isChecked()
        assert not app._auto_mute_action.isEnabled()
        app.close()

    def test_frames_are_saved_and_shown(self, qapp, tmp_path):
        app = self._app(qapp, tmp_path)
        app._server.extension.connected = True
        _feed(app, 2)
        assert len(app._visible_items()) == 2 and all(f.saved for f in app._visible_items())
        assert app._live_status_key() == "CAPTURING"
        assert app._notice_label.text() == NO_MODEL_CAPTURING_TEXT
        app.close()

    def test_first_model_turns_on_auto_mute_and_speeds_up_the_stream(self, qapp, tmp_path):
        app = self._app(qapp, tmp_path)
        app._server.extension.connected = True
        app._server.set_mode.reset_mock()
        _load_with_a_new_pipeline(app)
        assert app._auto_mute_action.isEnabled() and app._auto_mute_action.isChecked()
        app._server.set_mode.assert_called_with("active", interval_sec=app.args.interval)
        app.close()


def _load_with_a_new_pipeline(app):
    """Load a model the running pipeline can't swap in, so it's rebuilt."""
    pipeline = make_fake_pipeline()
    pipeline.can_swap = lambda bundle: False
    with patch("hush.v2app.os.path.isfile", return_value=True), \
         patch("hush.v2app.load_model", return_value={"extractor": "clip"}), \
         patch("hush.v2app.FramePipeline", return_value=pipeline):
        app._load_model("models/new.joblib")


class TestRebuildingThePipeline:
    @pytest.mark.parametrize("auto_mute", [True, False])
    def test_auto_mute_stays_as_it_was(self, make_app, auto_mute):
        app = make_app()
        app._session.pipeline.can_swap = lambda bundle: False
        app._set_auto_mute(auto_mute)
        _load_with_a_new_pipeline(app)
        assert app._session.auto_mute is auto_mute
        assert app._auto_mute_action.isChecked() is auto_mute


class TestZoomFromTheGrid:
    def test_double_click_opens_zoom_on_that_frame(self, make_app):
        app = make_app()
        _feed(app, 3)
        tile = next(w for w in app._grid_children if isinstance(w, FrameThumb) and w.idx == 2)
        with patch("hush.v2app.ZoomWindow") as zoom:
            tile.pressed.emit(2, False, False)
            tile.double_clicked.emit(2)
            tile.released.emit()
        items, start = zoom.call_args.args[:2]
        assert items[start] is tile.result

    def test_zoom_footer_matches_the_tile(self, make_app):
        from hush.grid_widgets import ZoomWindow, caption_text
        app = make_app()
        _feed_probs(app, AD_PROBS, 1)
        zoom = ZoomWindow([_newest(app)], 0)
        assert zoom._caption_label.text() == caption_text(_newest(app)) == "P(ad)=95%"
        zoom.close()

