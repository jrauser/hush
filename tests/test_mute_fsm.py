import pytest

from hush.mute_fsm import (
    HOLD_ENDED_BY_CONTENT, HOLD_ENDED_BY_MANUAL_MUTE, HOLD_ENDED_BY_USER, MuteFSM, MuteMode,
)


class TestInitialState:
    def test_starts_unmuted(self):
        fsm = MuteFSM()
        assert fsm.muted is False
        assert fsm.override is False
        assert fsm.ad_streak == 0
        assert fsm.ok_streak == 0


class TestMuteTransition:
    def test_mute_after_delay(self):
        fsm = MuteFSM(mute_delay=2)
        assert fsm.update('ad') is None
        assert fsm.update('ad') == 'mute'
        assert fsm.muted is True

    def test_no_mute_below_delay(self):
        fsm = MuteFSM(mute_delay=3)
        assert fsm.update('ad') is None
        assert fsm.update('ad') is None
        assert fsm.muted is False

    def test_mute_with_custom_delay(self):
        fsm = MuteFSM(mute_delay=4)
        for _ in range(3):
            assert fsm.update('ad') is None
        assert fsm.update('ad') == 'mute'


class TestUnmuteTransition:
    def test_unmute_after_delay(self):
        fsm = MuteFSM(mute_delay=1, unmute_delay=3)
        fsm.update('ad')  # mutes
        assert fsm.update('content') is None
        assert fsm.update('content') is None
        assert fsm.update('content') == 'unmute'
        assert fsm.muted is False

    def test_no_unmute_below_delay(self):
        fsm = MuteFSM(mute_delay=1, unmute_delay=3)
        fsm.update('ad')
        fsm.update('content')
        fsm.update('content')
        assert fsm.muted is True


class TestNeither:
    def test_neither_resets_both_streaks(self):
        fsm = MuteFSM(mute_delay=3)
        fsm.update('ad')
        fsm.update('ad')
        # One more ad would mute, but neither resets
        fsm.update('neither')
        assert fsm.ad_streak == 0
        assert fsm.ok_streak == 0
        assert fsm.update('ad') is None  # streak restarted

    def test_neither_holds_muted_state(self):
        fsm = MuteFSM(mute_delay=1, unmute_delay=3)
        fsm.update('ad')  # mutes
        assert fsm.muted is True
        fsm.update('neither')
        assert fsm.muted is True
        assert fsm.ok_streak == 0


class TestStreakReset:
    def test_ad_resets_ok_streak(self):
        fsm = MuteFSM(mute_delay=3, unmute_delay=3)
        fsm.update('content')
        fsm.update('content')
        assert fsm.ok_streak == 2
        fsm.update('ad')
        assert fsm.ok_streak == 0
        assert fsm.ad_streak == 1

    def test_alternating_never_triggers(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=2)
        for _ in range(20):
            assert fsm.update('ad') is None
            assert fsm.update('content') is None
        assert fsm.muted is False


class TestUserOverride:
    def test_override_stops_muting(self):
        fsm = MuteFSM(mute_delay=1, unmute_delay=2)
        fsm.update('ad')  # mutes
        assert fsm.muted is True
        # User manually unmutes
        fsm.update('ad', user_unmuted=True)
        assert fsm.override is True
        assert fsm.muted is False
        # More ads don't re-mute
        assert fsm.update('ad') is None
        assert fsm.muted is False

    def test_override_clears_after_content_run(self):
        fsm = MuteFSM(mute_delay=1, unmute_delay=2)
        fsm.update('ad')  # mutes
        fsm.update('ad', user_unmuted=True)  # override
        assert fsm.override is True
        fsm.update('content')
        assert fsm.override is True  # not enough yet
        fsm.update('content')
        assert fsm.override is False  # cleared
        # Normal behavior resumes
        assert fsm.update('ad') == 'mute'


class TestUserMutedOverride:
    def test_user_muted_enters_override(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=2)
        # FSM is unmuted, user manually mutes the tab
        fsm.update('content', user_muted=True)
        assert fsm.override is True
        assert fsm.muted is True

    def test_user_muted_prevents_unmute(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=2)
        fsm.update('content', user_muted=True)
        # Content keeps playing, but we don't unmute — user wants silence
        for _ in range(10):
            assert fsm.update('content') is None
        assert fsm.muted is True

    def test_user_muted_clears_on_user_unmute(self):
        fsm = MuteFSM(mute_delay=1, unmute_delay=2)
        # User manually mutes
        fsm.update('content', user_muted=True)
        assert fsm.override is True
        assert fsm.muted is True
        # User later manually unmutes
        fsm.update('content', user_unmuted=True)
        assert fsm.override is True  # now in unmute-override, clears after content run
        assert fsm.muted is False
        # Content run clears the override
        fsm.update('content')
        fsm.update('content')
        assert fsm.override is False
        # Normal behavior resumes — ads can trigger mute again
        assert fsm.update('ad') == 'mute'

    def test_user_muted_ok_streak_reset(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=2)
        # Build up a content streak
        fsm.update('content')
        fsm.update('content')
        assert fsm.ok_streak == 2
        # User manually mutes — ok_streak should reset
        fsm.update('content', user_muted=True)
        assert fsm.ok_streak == 0


class TestPause:
    def test_pause_suppresses_actions(self):
        fsm = MuteFSM(mute_delay=1)
        fsm.pause()
        assert fsm.update('ad') is None
        assert fsm.update('ad') is None
        assert fsm.update('ad') is None
        assert fsm.muted is False

    def test_resume_allows_actions(self):
        fsm = MuteFSM(mute_delay=1)
        fsm.pause()
        fsm.update('ad')
        fsm.update('ad')
        fsm.resume()
        # Streaks didn't accumulate while paused, so need fresh ads
        assert fsm.update('ad') == 'mute'


class TestFullCycle:
    def test_mute_unmute_cycle(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=3)
        # Content phase
        assert fsm.update('content') is None
        assert fsm.update('content') is None
        # Ad break starts
        assert fsm.update('ad') is None
        assert fsm.update('ad') == 'mute'
        assert fsm.muted is True
        # Ad continues (no action needed, already muted)
        assert fsm.update('ad') is None
        # Content resumes
        assert fsm.update('content') is None
        assert fsm.update('content') is None
        assert fsm.update('content') == 'unmute'
        assert fsm.muted is False


class TestHoldUnmuted:
    """After a Wrong mute: stay unmuted until a long run of content."""

    def _held(self, content_run=5):
        fsm = MuteFSM(mute_delay=2, unmute_delay=3)
        fsm.update('ad')
        fsm.update('ad')  # mutes
        fsm.hold_unmuted(content_run)
        return fsm

    def test_unmutes_at_once(self):
        fsm = self._held()
        assert not fsm.muted
        assert fsm.hold is not None

    def test_ignores_ad_runs(self):
        fsm = self._held()
        for _ in range(10):
            assert fsm.update('ad') is None
        assert not fsm.muted

    def test_a_short_content_run_does_not_end_it(self):
        fsm = self._held(content_run=5)
        for label in ['content'] * 4 + ['ad', 'ad']:
            assert fsm.update(label) is None
        assert not fsm.muted
        assert fsm.hold is not None

    def test_a_long_enough_content_run_ends_it(self):
        fsm = self._held(content_run=5)
        for _ in range(5):
            fsm.update('content')
        assert fsm.hold is None
        assert not fsm.override
        fsm.update('ad')
        assert fsm.update('ad') == 'mute'  # back to normal

    def test_content_before_the_hold_does_not_count(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=3)
        for _ in range(4):
            fsm.update('content')
        fsm.hold_unmuted(5)
        fsm.update('content')
        assert fsm.hold is not None

    def test_keeps_stats(self):
        fsm = self._held(content_run=5)
        for label in ['content', 'content', 'ad', 'ad', 'ad', 'content']:
            fsm.update(label)
        assert fsm.hold.frames == 6
        assert fsm.hold.longest_content_run == 2
        assert fsm.hold.longest_ad_run == 3

    def test_a_later_manual_unmute_uses_the_usual_delay(self):
        fsm = self._held(content_run=5)
        for _ in range(5):
            fsm.update('content')  # the hold ends
        fsm.update('ad')
        fsm.update('ad')  # mutes
        fsm.update('ad', user_unmuted=True)
        for _ in range(3):
            fsm.update('content')
        assert not fsm.override

    def test_a_manual_mute_ends_it(self):
        fsm = self._held()
        fsm.update('content', user_muted=True)
        assert fsm.muted
        assert fsm.hold is None


class TestHoldControls:
    def _held(self, content_run=5):
        fsm = MuteFSM(mute_delay=2, unmute_delay=3)
        fsm.hold_unmuted(content_run)
        return fsm

    def test_frames_remaining_counts_down_and_restarts_on_ad(self):
        fsm = self._held(content_run=5)
        assert fsm.override_frames_remaining() == 5
        fsm.update('content')
        fsm.update('content')
        assert fsm.override_frames_remaining() == 3
        fsm.update('ad')
        assert fsm.override_frames_remaining() == 5

    def test_no_frames_remaining_without_an_override(self):
        assert MuteFSM().override_frames_remaining() == 0

    def test_cancel_goes_back_to_normal(self):
        fsm = self._held()
        hold = fsm.hold
        fsm.cancel_override()
        assert fsm.hold is None and not fsm.override
        assert hold.ended_by == HOLD_ENDED_BY_USER
        fsm.update('ad')
        assert fsm.update('ad') == 'mute'

    def test_records_how_it_ended(self):
        fsm = self._held(content_run=2)
        hold = fsm.hold
        fsm.update('content')
        fsm.update('content')
        assert hold.ended_by == HOLD_ENDED_BY_CONTENT
        fsm = self._held()
        hold = fsm.hold
        fsm.update('content', user_muted=True)
        assert hold.ended_by == HOLD_ENDED_BY_MANUAL_MUTE


class TestAnyOverride:
    """The countdown and Cancel work for every unmuted override, not just a Wrong mute's."""

    def _manually_unmuted(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=3)
        fsm.update('ad')
        fsm.update('ad')  # mutes
        fsm.update('ad', user_unmuted=True)
        return fsm

    def test_a_manual_unmute_counts_down_its_own_run(self):
        fsm = self._manually_unmuted()
        assert fsm.override and fsm.hold is None
        assert fsm.override_frames_remaining() == 3
        fsm.update('content')
        assert fsm.override_frames_remaining() == 2

    def test_a_manual_unmute_can_be_cancelled(self):
        fsm = self._manually_unmuted()
        fsm.cancel_override()
        assert not fsm.override
        fsm.update('ad')
        assert fsm.update('ad') == 'mute'

    def test_a_muted_override_has_no_countdown_and_is_not_cancelled(self):
        fsm = MuteFSM()
        fsm.update('content', user_muted=True)
        assert fsm.mode == MuteMode.OVERRIDE_AFTER_MUTE
        assert fsm.override_frames_remaining() == 0
        fsm.cancel_override()
        assert fsm.override and fsm.muted


class TestModes:
    """One named mode; muted and override are views of it."""

    def test_each_transition_lands_in_the_named_mode(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=3)
        assert fsm.mode == MuteMode.UNMUTED
        fsm.update('ad')
        fsm.update('ad')
        assert fsm.mode == MuteMode.MUTED
        fsm.update('ad', user_unmuted=True)
        assert fsm.mode == MuteMode.OVERRIDE_AFTER_UNMUTE
        fsm.update('content', user_muted=True)
        assert fsm.mode == MuteMode.OVERRIDE_AFTER_MUTE
        fsm.hold_unmuted(5)
        assert fsm.mode == MuteMode.OVERRIDE_AFTER_WRONG_MUTE
        fsm.cancel_override()
        assert fsm.mode == MuteMode.UNMUTED

    @pytest.mark.parametrize("mode, muted, override", [
        (MuteMode.UNMUTED, False, False),
        (MuteMode.MUTED, True, False),
        (MuteMode.OVERRIDE_AFTER_UNMUTE, False, True),
        (MuteMode.OVERRIDE_AFTER_WRONG_MUTE, False, True),
        (MuteMode.OVERRIDE_AFTER_MUTE, True, True),
    ])
    def test_views_follow_the_mode(self, mode, muted, override):
        fsm = MuteFSM()
        fsm.mode = mode
        assert (fsm.muted, fsm.override) == (muted, override)

    def test_hold_stats_exist_exactly_after_a_wrong_mute(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=3)
        fsm.hold_unmuted(2)
        assert fsm.hold is not None
        for label in ('content', 'content'):
            fsm.update(label)
        assert fsm.mode == MuteMode.UNMUTED and fsm.hold is None


class TestRelease:
    def test_forgets_the_mute_and_waits(self):
        fsm = MuteFSM(mute_delay=2, unmute_delay=3)
        fsm.update('ad')
        fsm.update('ad')
        fsm.release()
        assert fsm.paused and not fsm.muted and fsm.mode == MuteMode.UNMUTED
        assert fsm.update('ad') is None

    def test_ends_a_wrong_mute_hold(self):
        fsm = MuteFSM()
        fsm.hold_unmuted(5)
        hold = fsm.hold
        fsm.release()
        assert fsm.hold is None and hold.ended_by == "turning Auto mute off"

