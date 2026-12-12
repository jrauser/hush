"""Which frames the desktop's live grid shows, and holding them still.

The live grid normally shows the newest frames, so it shifts every time a
frame arrives. While the user is selecting frames that makes clicking a
moving target, so the display can be frozen: it keeps showing the frames
that were visible at that moment while monitoring carries on underneath.

No Qt here; HushApp decides when to freeze and thaw.
"""

from typing import Optional, Sequence

from hush.frame_pipeline import FrameResult


class LiveDisplay:
    def __init__(self, size: int):
        self._size = size
        self._frozen: Optional[tuple[FrameResult, ...]] = None
        self._frame_count_at_freeze = 0

    @property
    def frozen(self) -> bool:
        return self._frozen is not None

    @property
    def frame_count_at_freeze(self) -> int:
        """The app's running frame count when the display froze (drives grid layout)."""
        return self._frame_count_at_freeze

    def visible(self, history: Sequence[FrameResult]) -> list[FrameResult]:
        """Frames to draw, newest first."""
        if self._frozen is not None:
            return list(self._frozen)
        return self._newest(history)

    def freeze(self, history: Sequence[FrameResult], frame_count: int, at_least: int = 0):
        """Hold the currently visible frames. No-op if already frozen.

        `at_least` shows more than the usual number of newest frames, for
        example to fit a whole missed ad.
        """
        if self._frozen is None:
            self._frozen = tuple(self._newest(history, max(self._size, at_least)))
            self._frame_count_at_freeze = frame_count

    def thaw(self):
        self._frozen = None

    def new_since_freeze(self, history: Sequence[FrameResult]) -> int:
        """How many frames arrived after the display froze (0 when not frozen)."""
        return len(self.new_frames(history))

    def new_frames(self, history: Sequence[FrameResult]) -> list[FrameResult]:
        """Frames that arrived after the display froze, newest first (none when not frozen)."""
        if self._frozen is None:
            return []
        newest_shown = self._frozen[0] if self._frozen else None
        frames = []
        for frame in reversed(history):
            if frame is newest_shown:
                break
            frames.append(frame)
        return frames

    def must_thaw_before_evicting(self, frame: FrameResult) -> bool:
        """True if `frame` is on the frozen display; it can't be shown once it's gone."""
        return self._frozen is not None and any(f is frame for f in self._frozen)

    def _newest(self, history: Sequence[FrameResult],
                count: Optional[int] = None) -> list[FrameResult]:
        return list(reversed(history))[:count or self._size]
