"""Tests for LiveDisplay: which frames the live grid shows, and freezing."""

from hush.frame_pipeline import FrameResult
from hush.live_display import LiveDisplay

SIZE = 4


def _frames(n, start=0):
    return [
        FrameResult(path=f"/t/{i}.jpg", captured_at="", pred_label="content",
                    prob_ad=0.0, probs=[0, 1, 0], uncertain=False, fsm_action=None)
        for i in range(start, start + n)
    ]


def test_shows_newest_first_capped():
    history = _frames(6)
    assert LiveDisplay(SIZE).visible(history) == history[::-1][:SIZE]


def test_freeze_holds_frames_while_history_grows():
    history = _frames(6)
    display = LiveDisplay(SIZE)
    display.freeze(history, frame_count=6)
    shown = display.visible(history)
    history += _frames(3, start=6)
    assert display.visible(history) == shown
    assert len(display.new_frames(history)) == 3
    assert display.layout_frame_count(9, history) == 6


def test_freeze_can_hold_more_than_the_usual_size():
    history = _frames(10)
    display = LiveDisplay(SIZE)
    display.freeze(history, frame_count=10, at_least=7)
    assert display.visible(history) == history[::-1][:7]


def test_freeze_never_holds_fewer_than_the_usual_size():
    history = _frames(10)
    display = LiveDisplay(SIZE)
    display.freeze(history, frame_count=10, at_least=2)
    assert len(display.visible(history)) == SIZE


def test_second_freeze_keeps_first_snapshot():
    history = _frames(6)
    display = LiveDisplay(SIZE)
    display.freeze(history, frame_count=6)
    shown = display.visible(history)
    history += _frames(2, start=6)
    display.freeze(history, frame_count=8)
    assert display.visible(history) == shown


def test_thaw_with_nothing_new_is_live_at_once():
    history = _frames(6)
    display = LiveDisplay(SIZE)
    display.freeze(history, frame_count=6)
    display.thaw(history)
    assert not display.frozen and not display.catching_up
    assert display.visible(history)[0] is history[-1]


def test_freeze_with_empty_history():
    display = LiveDisplay(SIZE)
    display.freeze([], frame_count=0)
    assert display.visible([]) == []
    assert len(display.new_frames(_frames(2))) == 2


def test_must_thaw_only_for_frames_on_screen():
    history = _frames(6)
    display = LiveDisplay(SIZE)
    assert not display.must_thaw_before_evicting(history[-1])  # not frozen
    display.freeze(history, frame_count=6)
    assert display.must_thaw_before_evicting(history[-1])
    assert not display.must_thaw_before_evicting(history[0])  # never shown


def test_new_frames_newest_first():
    history = _frames(6)
    display = LiveDisplay(SIZE)
    display.freeze(history, frame_count=6)
    history += _frames(3, start=6)
    assert display.new_frames(history) == history[::-1][:3]


def test_no_new_frames_when_not_frozen():
    assert LiveDisplay(SIZE).new_frames(_frames(6)) == []


class TestCatchingUp:
    """After a release, the frames that arrived meanwhile move in a few at a time."""

    def _released(self, new=5):
        history = _frames(6)
        display = LiveDisplay(SIZE)
        display.freeze(history, frame_count=6)
        history += _frames(new, start=6)
        display.thaw(history)
        return display, history

    def test_starts_from_what_was_held(self):
        display, history = self._released()
        assert display.catching_up
        assert display.visible(history)[0] is history[5]  # the newest frame that was held
        assert len(display.new_frames(history)) == 5

    def test_layout_follows_the_frames_shown(self):
        display, history = self._released()
        assert display.layout_frame_count(11, history) == 6
        display.advance(history, 2)
        assert display.layout_frame_count(11, history) == 8

    def test_advance_moves_frames_in_until_caught_up(self):
        display, history = self._released()
        display.advance(history, 2)
        assert display.visible(history)[0] is history[7]
        assert len(display.new_frames(history)) == 3
        display.advance(history, 10)
        assert not display.catching_up
        assert display.visible(history)[0] is history[-1]
        assert display.new_frames(history) == []

    def test_frames_arriving_during_catch_up_join_the_queue(self):
        display, history = self._released(new=2)
        history += _frames(1, start=8)
        assert len(display.new_frames(history)) == 3

    def test_freezing_mid_catch_up_holds_what_is_on_screen(self):
        display, history = self._released()
        display.advance(history, 2)
        on_screen = display.visible(history)
        display.freeze(history, frame_count=11)
        assert display.visible(history) == on_screen
        assert not display.catching_up
        assert display.layout_frame_count(11, history) == 8

    def test_freezing_for_a_missed_ad_skips_to_the_newest(self):
        display, history = self._released()
        display.freeze(history, frame_count=11, at_least=SIZE + 1)
        assert display.visible(history)[0] is history[-1]

    def test_a_lost_marker_ends_the_catch_up(self):
        display, history = self._released()
        display.advance([], 1)
        assert not display.catching_up

    def test_finish(self):
        display, history = self._released()
        display.finish_catching_up()
        assert display.visible(history)[0] is history[-1]


class TestStripFrames:
    def test_held_shows_everything_that_arrived(self):
        history = _frames(6)
        display = LiveDisplay(SIZE)
        display.freeze(history, frame_count=6)
        history += _frames(3, start=6)
        assert display.strip_frames(history) == history[::-1][:3]

    def test_catching_up_only_drains(self):
        history = _frames(6)
        display = LiveDisplay(SIZE)
        display.freeze(history, frame_count=6)
        history += _frames(3, start=6)
        display.thaw(history)
        history += _frames(1, start=9)  # arrives mid-drain
        assert display.strip_frames(history) == history[::-1][1:4]
        assert len(display.new_frames(history)) == 4  # but it's in the queue
        display.advance(history, 3)
        assert display.strip_frames(history) == []
        assert display.catching_up  # the late frame is still to land
        display.advance(history, 1)
        assert not display.catching_up
