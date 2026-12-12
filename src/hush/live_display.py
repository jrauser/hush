"""Which frames the desktop's live grid shows, holding them still, and catching up.

The live grid normally shows the newest frames, so it shifts every time a
frame arrives. While the user is selecting frames that makes clicking a
moving target, so the display can be frozen: it keeps showing the frames
that were visible at that moment while monitoring carries on underneath.

When it's released, it doesn't jump to the newest frames. It catches up:
the frames that arrived meanwhile move in a few at a time (advance), so the
user sees what happened.

No Qt here; HushApp decides when to freeze and thaw, and paces the catch-up.
"""

from typing import Optional, Sequence

from hush.frame_pipeline import FrameResult


class LiveDisplay:
    def __init__(self, size: int):
        self._size = size
        self._frozen: Optional[tuple[FrameResult, ...]] = None
        self._frame_count_at_freeze = 0
        # While catching up: the newest frame shown so far, and the newest
        # frame there was when the grid was released.
        self._caught_up_to: Optional[FrameResult] = None
        self._newest_at_release: Optional[FrameResult] = None

    @property
    def frozen(self) -> bool:
        return self._frozen is not None

    @property
    def catching_up(self) -> bool:
        return self._caught_up_to is not None

    def visible(self, history: Sequence[FrameResult]) -> list[FrameResult]:
        """Frames to draw, newest first."""
        if self._frozen is not None:
            return list(self._frozen)
        return self._newest(self._shown_history(history))

    def layout_frame_count(self, frame_count: int, history: Sequence[FrameResult]) -> int:
        """The running frame count the grid's layout should follow.

        Held: the count when it froze, so nothing moves. Catching up: the count
        as of the newest frame shown so far.
        """
        if self._frozen is not None:
            return self._frame_count_at_freeze
        return frame_count - len(self.new_frames(history))

    def freeze(self, history: Sequence[FrameResult], frame_count: int, at_least: int = 0):
        """Hold the frames on screen now. No-op if already frozen.

        `at_least` shows more than the usual number of newest frames, for
        example to fit a whole missed ad; that also skips any catch-up still
        in progress, since it wants everything up to the newest frame.
        """
        if self._frozen is not None:
            return
        if at_least:
            self._caught_up_to = None
        self._frame_count_at_freeze = self.layout_frame_count(frame_count, history)
        self._frozen = tuple(
            self._newest(self._shown_history(history), max(self._size, at_least)))
        self._caught_up_to = None

    def thaw(self, history: Sequence[FrameResult]):
        """Release the hold and start catching up from what was on screen."""
        held, self._frozen = self._frozen, None
        if held and any(f is held[0] for f in history) and history[-1] is not held[0]:
            self._caught_up_to = held[0]
            self._newest_at_release = history[-1]

    def advance(self, history: Sequence[FrameResult], frames: int):
        """Catch up by `frames` more frames; stops catching up at the newest."""
        if self._caught_up_to is None:
            return
        shown = self._index_in(history, self._caught_up_to)
        target = None if shown is None else shown + frames
        if target is None or target >= len(history) - 1:
            self._caught_up_to = None
        else:
            self._caught_up_to = history[target]

    def finish_catching_up(self):
        self._caught_up_to = None

    def new_frames(self, history: Sequence[FrameResult]) -> list[FrameResult]:
        """Frames not yet on the grid, newest first: those that arrived after it
        froze, or those it hasn't caught up to yet. None while live."""
        if self._frozen is not None:
            marker = self._frozen[0] if self._frozen else None
        elif self._caught_up_to is not None:
            marker = self._caught_up_to
        else:
            return []
        frames = []
        for frame in reversed(history):
            if frame is marker:
                break
            frames.append(frame)
        return frames

    def strip_frames(self, history: Sequence[FrameResult]) -> list[FrameResult]:
        """What the strip shows, newest first.

        Held: every frame that arrived since. Catching up: only those that were
        waiting at the release, so the strip just drains; a frame arriving
        meanwhile skips the strip and lands in the grid in its turn.
        """
        waiting = self.new_frames(history)
        if self._frozen is not None or self._caught_up_to is None:
            return waiting
        if not any(f is self._newest_at_release for f in waiting):
            # Either everything waiting at the release is in the grid, or that
            # frame aged out of the history (then show what's left).
            landed = any(f is self._newest_at_release for f in history)
            return [] if landed else waiting
        while waiting[0] is not self._newest_at_release:
            waiting.pop(0)
        return waiting

    def must_thaw_before_evicting(self, frame: FrameResult) -> bool:
        """True if `frame` is on the frozen display; it can't be shown once it's gone."""
        return self._frozen is not None and any(f is frame for f in self._frozen)

    def _shown_history(self, history: Sequence[FrameResult]) -> Sequence[FrameResult]:
        """History up to the newest frame shown (all of it unless catching up)."""
        if self._caught_up_to is None:
            return history
        shown = self._index_in(history, self._caught_up_to)
        return history if shown is None else list(history)[:shown + 1]

    @staticmethod
    def _index_in(history: Sequence[FrameResult], frame: FrameResult) -> Optional[int]:
        return next((i for i, f in enumerate(history) if f is frame), None)

    def _newest(self, history: Sequence[FrameResult],
                count: Optional[int] = None) -> list[FrameResult]:
        return list(reversed(history))[:count or self._size]
