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
    assert display.new_since_freeze(history) == 3
    assert display.frame_count_at_freeze == 6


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


def test_thaw_returns_to_newest():
    history = _frames(6)
    display = LiveDisplay(SIZE)
    display.freeze(history, frame_count=6)
    history += _frames(2, start=6)
    display.thaw()
    assert not display.frozen
    assert display.visible(history)[0] is history[-1]
    assert display.new_since_freeze(history) == 0


def test_freeze_with_empty_history():
    display = LiveDisplay(SIZE)
    display.freeze([], frame_count=0)
    assert display.visible([]) == []
    assert display.new_since_freeze(_frames(2)) == 2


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
