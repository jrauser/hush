"""Tests for MonitorSession: frames, Wrong mute, undo, relabeling and missed ads.

The session is plain Python, so it's tested directly: no QApplication, no
window. The pipeline is the shared fake (real FSM and storage, fake
classifier); `audio` is a mock standing in for the extension.
"""

import os
from unittest.mock import MagicMock

import numpy as np
import pytest

from hush.corrections import EDGE_START, frames_for_seconds
from hush.monitor_session import WRONG_MUTE_HOLD_S, MonitorSession
from tests.fakes import make_fake_pipeline, make_jpeg_bytes

AD = [0.95, 0.03, 0.02]
CONTENT = [0.03, 0.95, 0.02]
INTERVAL_S = 2.0
HOLD_FRAMES = frames_for_seconds(WRONG_MUTE_HOLD_S, INTERVAL_S)


class Harness:
    """A session, its audio, and a way to feed it frames with given predictions."""

    def __init__(self, history_size=150):
        self.audio = MagicMock()
        self.interval_s = INTERVAL_S
        self.session = MonitorSession(self.audio, interval_s=lambda: self.interval_s,
                                      history_size=history_size)
        self.session.pipeline = make_fake_pipeline(mute_delay=2, unmute_delay=3)

    def feed(self, *probs_per_frame):
        for probs in probs_per_frame:
            self.session.pipeline._clf.predict_proba.return_value = np.array([probs])
            self.session.process_frame(make_jpeg_bytes(), "")
        return list(self.session.history)

    @property
    def fsm(self):
        return self.session.pipeline.fsm


@pytest.fixture
def h():
    return Harness()


class TestFrames:
    def test_the_fsm_mutes_and_unmutes_through_audio(self, h):
        h.feed(AD, AD)
        h.audio.mute.assert_called_once()
        h.feed(CONTENT, CONTENT, CONTENT)
        h.audio.unmute.assert_called_once()

    def test_counts_frames_beyond_the_history(self):
        h = Harness(history_size=3)
        h.feed(*[CONTENT] * 5)
        assert h.session.frame_count == 5
        assert len(h.session.history) == 3

    def test_reports_the_frame_that_aged_out(self):
        h = Harness(history_size=2)
        first = h.feed(CONTENT)[0]
        h.feed(CONTENT)
        h.session.pipeline._clf.predict_proba.return_value = np.array([CONTENT])
        processed = h.session.process_frame(make_jpeg_bytes(), "")
        assert processed.evicted is first

    def test_nothing_without_a_model_or_while_paused(self, h):
        h.fsm.pause()
        assert h.session.process_frame(make_jpeg_bytes(), "") is None
        h.session.pipeline = None
        assert h.session.process_frame(make_jpeg_bytes(), "") is None

    def test_a_manual_unmute_reaches_the_fsm_with_the_next_frame(self, h):
        h.feed(AD, AD)
        h.session.manual_mute_changed(False)
        h.feed(AD)
        assert h.fsm.override and not h.fsm.muted

    def test_losing_the_connection_forgets_a_pending_manual_mute(self, h):
        h.session.manual_mute_changed(True)
        h.session.connection_lost()
        h.feed(CONTENT)
        assert not h.fsm.muted


class TestReset:
    def test_unmutes_if_muted_and_discards_everything(self, h):
        frames = h.feed(AD, AD)
        h.session.reset()
        h.audio.unmute.assert_called_once()
        assert h.session.pipeline is None
        assert len(h.session.history) == 0 and h.session.frame_count == 0
        assert not any(os.path.exists(f.path) for f in frames)  # temp frames deleted

    def test_leaves_audio_alone_if_unmuted(self, h):
        h.feed(CONTENT)
        h.session.reset()
        h.audio.unmute.assert_not_called()

    def test_unmutes_a_missed_ad_mute_the_fsm_hasnt_seen(self, h):
        h.feed(*[CONTENT] * 5)
        h.session.start_missed_ad()
        h.session.reset()
        h.audio.unmute.assert_called_once()

    def test_forgets_pending_manual_mutes(self, h):
        h.session.manual_mute_changed(True)
        h.session.reset()
        h.session.pipeline = make_fake_pipeline()
        h.feed(CONTENT)
        assert not h.fsm.muted


class TestWrongMute:
    def test_while_muted_unmutes_and_relabels_episode(self, h):
        frames = h.feed(CONTENT, CONTENT, AD, AD, AD)
        assert h.fsm.muted

        h.session.fix_wrong_mute()

        h.audio.unmute.assert_called_once()
        assert not h.fsm.muted
        assert h.fsm.hold is not None
        assert [f.relabeled for f in frames] == [False, False, True, True, True]
        assert all(f.user_label == "content" for f in frames[2:])
        assert h.session.pipeline.store.get_by_filename(frames[2].path)["label"] == "content"

    def test_after_fsm_unmuted_relabels_without_unmuting(self, h):
        frames = h.feed(AD, AD, CONTENT, CONTENT, CONTENT, CONTENT)
        assert not h.fsm.muted

        h.session.fix_wrong_mute()

        h.audio.unmute.assert_called_once()  # the FSM's own unmute, not Wrong mute's
        assert h.fsm.hold is not None  # still wary: it misread the screen
        # The ad streak plus the frames while muted; not the unmute frame or later.
        assert [f.relabeled for f in frames] == [True, True, True, True, False, False]

    def test_available_shortly_after_hush_unmutes(self, h):
        h.feed(AD, AD, CONTENT, CONTENT, CONTENT)  # Hush unmutes on the last one
        assert not h.fsm.muted
        h.feed(CONTENT, CONTENT)  # 4 s after the unmute, with 2 s frames
        assert h.session.fixable_mute_episode() is not None

    def test_not_available_once_the_moment_has_passed(self, h):
        h.feed(AD, AD, CONTENT, CONTENT, CONTENT, CONTENT, CONTENT, CONTENT)  # 6 s after
        assert h.session.fixable_mute_episode() is None
        h.session.fix_wrong_mute()
        assert h.session.last_correction is None
        assert h.fsm.hold is None

    def test_available_however_long_hush_stays_muted(self, h):
        h.feed(*[AD] * 40)
        assert h.session.fixable_mute_episode() is not None

    def test_second_press_is_noop(self, h):
        h.feed(AD, AD)
        h.session.fix_wrong_mute()
        first = h.session.last_correction

        h.session.fix_wrong_mute()

        assert h.session.last_correction is first
        assert h.audio.unmute.call_count == 1

    def test_no_episode_does_nothing(self, h):
        h.feed(CONTENT, CONTENT)
        h.session.fix_wrong_mute()
        assert h.session.last_correction is None
        h.audio.unmute.assert_not_called()

    def test_new_mute_after_correction_can_be_fixed(self, h):
        h.feed(AD, AD)
        h.session.fix_wrong_mute()
        # The FSM holds until a long content run, then a new ad mutes.
        h.feed(*[CONTENT] * HOLD_FRAMES, AD, AD)
        assert h.session.fixable_mute_episode() is not None

    def test_holds_through_a_flapping_bio(self, h):
        h.feed(AD, AD)
        h.audio.reset_mock()
        h.session.fix_wrong_mute()
        for _ in range(5):  # short content runs, then ad again: a bio
            h.feed(CONTENT, CONTENT, CONTENT, AD, AD, AD)
        assert not h.fsm.muted
        h.audio.mute.assert_not_called()

    def test_hold_length_follows_the_interval(self, h):
        h.interval_s = 1.0
        h.feed(AD, AD)
        h.session.fix_wrong_mute()
        assert h.fsm.hold.content_run == WRONG_MUTE_HOLD_S

    def test_cancel_override_ends_the_hold(self, h):
        h.feed(AD, AD)
        h.session.fix_wrong_mute()
        h.session.cancel_override()
        assert h.fsm.hold is None and not h.fsm.override


class TestUndo:
    def test_undo_wrong_mute(self, h):
        frames = h.feed(CONTENT, AD, AD)
        h.session.fix_wrong_mute()

        h.session.undo_correction()

        assert not any(f.relabeled for f in frames)
        assert h.session.last_correction is None
        # The episode can be corrected again.
        assert h.session.fixable_mute_episode() is not None

    def test_undo_with_nothing_to_undo(self, h):
        h.feed(CONTENT)
        h.session.undo_correction()
        assert h.session.last_correction is None


class TestRelabel:
    def test_relabels_frame_by_id(self, h):
        frames = h.feed(CONTENT, CONTENT)
        h.session.relabel_frame_by_id(frames[0].frame_id, "ad")
        assert frames[0].user_label == "ad"
        assert h.session.last_correction.frames == (frames[0],)

    def test_unknown_frame_is_ignored(self, h):
        h.feed(CONTENT)
        h.session.relabel_frame_by_id("gone.jpg", "ad")
        assert h.session.last_correction is None


class TestMissedAd:
    def test_start_mutes_through_the_manual_mute_path(self, h):
        h.feed(*[CONTENT] * 10)
        h.session.start_missed_ad()
        h.audio.mute.assert_called_once()
        assert h.session.missed_ad.is_open
        h.feed(CONTENT)  # the FSM sees the manual mute and holds it
        assert h.fsm.override_is_muted

    def test_second_start_ignored(self, h):
        h.feed(*[CONTENT] * 10)
        h.session.start_missed_ad()
        first = h.session.missed_ad
        h.session.start_missed_ad()
        assert h.session.missed_ad is first
        assert h.audio.mute.call_count == 1

    def test_end_before_any_frame_cancels_the_pending_mute(self, h):
        h.feed(*[CONTENT] * 10)
        h.session.start_missed_ad()
        h.session.end_missed_ad()
        h.audio.unmute.assert_called_once()
        h.feed(CONTENT)
        assert not h.fsm.override  # the FSM never saw the mute

    def test_end_after_the_fsm_saw_the_mute_unmutes_manually(self, h):
        h.feed(*[CONTENT] * 10)
        h.session.start_missed_ad()
        h.feed(CONTENT)  # consumes the manual mute
        h.session.end_missed_ad()
        assert not h.session.missed_ad.is_open
        h.feed(CONTENT)
        assert not h.fsm.muted and h.fsm.override  # back through the manual-unmute path

    def test_mark_labels_range_as_ad(self, h):
        frames = h.feed(*[CONTENT] * 10)
        h.session.start_missed_ad()
        h.session.nudge_missed_ad(EDGE_START, -1)
        h.session.mark_missed_ad()

        # Uniform fake features: fallback start 5 frames back, nudged one earlier.
        assert [f.user_label for f in frames] == [None] * 4 + ["ad"] * 6
        assert h.session.missed_ad is None
        assert h.session.last_correction.label == "ad"
        h.audio.unmute.assert_called_once()  # marking an open range ends it

    def test_mark_is_undoable(self, h):
        frames = h.feed(*[CONTENT] * 10)
        h.session.start_missed_ad()
        h.session.mark_missed_ad()
        h.session.undo_correction()
        assert not any(f.relabeled for f in frames)

    def test_cancel_unmutes_and_labels_nothing(self, h):
        frames = h.feed(*[CONTENT] * 10)
        h.session.start_missed_ad()
        h.session.cancel_missed_ad()
        h.audio.unmute.assert_called_once()
        assert h.session.missed_ad is None
        assert not any(f.relabeled for f in frames)

    def test_start_is_refused_while_hush_has_muted(self, h):
        h.feed(AD, AD)  # Hush muted on its own: the ad wasn't missed
        h.audio.reset_mock()
        h.session.start_missed_ad()
        assert h.session.missed_ad is None
        h.audio.mute.assert_not_called()

    def test_flow_follows_the_range(self, h):
        h.feed(*[CONTENT] * 10)
        assert h.session.flow.name == "NONE"
        h.session.start_missed_ad()
        assert h.session.flow.name == "AD_PLAYING" and h.session.missed_ad_playing
        h.session.end_missed_ad()
        assert h.session.flow.name == "AD_OVER" and not h.session.missed_ad_playing
