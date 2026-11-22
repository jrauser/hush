"""Pure logic for correcting the live monitor's mistakes.

Two questions, answered from the rolling frame history alone:

* Which frames led to the most recent mute? (A "wrong mute" relabels them.)
* Where did an ad the classifier missed start? (A "missed ad" range begins there.)

No I/O, no GUI. Callers own the history and act on the answers.
"""

from typing import Optional, Sequence

import numpy as np

from hush.frame_pipeline import FrameResult

# A change point needs at least this many frames on each side.
CHANGE_POINT_MIN_SEGMENT = 2
# Accept a split only if it cuts the unsplit spread to at most this fraction.
# Initial guess, to be tuned from the logged guesses of real missed ads.
CHANGE_POINT_MAX_RATIO = 0.7
# Spread at or below this (on unit vectors) means the frames are identical
# up to floating-point rounding: there is nothing to split.
NEGLIGIBLE_SPREAD = 1e-9


def last_mute_episode(history: Sequence[FrameResult]) -> Optional[list[FrameResult]]:
    """Frames behind the newest mute Hush made on its own, oldest first.

    The episode is the run of ad-predicted frames that triggered the mute,
    plus every frame after it while the FSM stayed muted. Manual mutes leave
    no fsm_action, so they never form an episode. Returns None if no mute is
    left in the history.
    """
    frames = list(history)
    mute_idx = _index_of_last_mute(frames)
    if mute_idx is None:
        return None

    start = mute_idx
    while start > 0 and frames[start - 1].pred_label == "ad":
        start -= 1

    end = mute_idx
    while end + 1 < len(frames) and frames[end + 1].muted:
        end += 1

    return frames[start:end + 1]


def _index_of_last_mute(frames: list[FrameResult]) -> Optional[int]:
    for i in range(len(frames) - 1, -1, -1):
        if frames[i].fsm_action == "mute":
            return i
    return None


def guess_ad_start(
    features: np.ndarray,
    *,
    min_segment: int = CHANGE_POINT_MIN_SEGMENT,
    max_ratio: float = CHANGE_POINT_MAX_RATIO,
) -> Optional[int]:
    """Index of the first ad frame in a window that ends inside an ad.

    Finds the single split that best divides the window into two visually
    coherent segments: within-segment spread (sum of squared distances to
    each segment's mean) is minimized. Comparing segments rather than
    neighboring frames means scene cuts inside an ad don't look like the
    boundary.

    Args:
        features: shape [n_frames, D], oldest first; one row per frame.
        min_segment: minimum frames on each side of the split.
        max_ratio: the best split must reduce spread to at most this
            fraction of the unsplit window's, or there's no clear boundary.

    Returns:
        The index where the second segment starts, or None if the window is
        too short or no split is clear enough.
    """
    n_frames = len(features)
    if n_frames < 2 * min_segment:
        return None

    unit = _normalize_rows(np.asarray(features, dtype=float))
    unsplit = _spread(unit)
    if unsplit <= NEGLIGIBLE_SPREAD:
        return None

    splits = range(min_segment, n_frames - min_segment + 1)
    costs = [_spread(unit[:k]) + _spread(unit[k:]) for k in splits]
    best = int(np.argmin(costs))
    if costs[best] / unsplit > max_ratio:
        return None
    return splits[best]


def _normalize_rows(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    return x / np.where(norms == 0.0, 1.0, norms)


def _spread(segment: np.ndarray) -> float:
    return float(((segment - segment.mean(axis=0)) ** 2).sum())


# ── Missed-ad range ───────────────────────────────────────────────────────────

# How far back to look for the start of an ad the classifier missed.
MISSED_AD_MAX_LOOKBACK_S = 60
# Start used when there's no clear change point: assume a quick reaction.
MISSED_AD_FALLBACK_S = 10

GUESS_CHANGE_POINT = "change-point"
GUESS_FALLBACK = "fallback"

EDGE_START = "start"
EDGE_END = "end"


def frames_for_seconds(seconds: float, interval_s: float) -> int:
    """How many captured frames span `seconds` at the given capture interval."""
    return max(1, round(seconds / interval_s))


def initial_ad_start(history: Sequence[FrameResult], interval_s: float) -> tuple[int, str]:
    """Index in history where a missed ad that is playing now probably began.

    Returns (index, how): how is GUESS_CHANGE_POINT when the features showed a
    clear boundary, else GUESS_FALLBACK (a fixed lookback).
    """
    frames = list(history)
    n_frames = len(frames)
    window = min(n_frames, frames_for_seconds(MISSED_AD_MAX_LOOKBACK_S, interval_s))
    first = n_frames - window
    recent = frames[first:]
    if all(r.features is not None for r in recent):
        split = guess_ad_start(np.stack([r.features for r in recent]))
        if split is not None:
            return first + split, GUESS_CHANGE_POINT
    fallback = frames_for_seconds(MISSED_AD_FALLBACK_S, interval_s)
    return max(0, n_frames - fallback), GUESS_FALLBACK


class MissedAdRange:
    """A span of frames being bracketed as an ad the classifier missed.

    Edges are frame ids, so they stay put as new frames arrive. While the
    range is open (the ad is still playing) its end follows the newest frame.
    """

    def __init__(self, history: Sequence[FrameResult], interval_s: float):
        if not history:
            raise ValueError("no frames to bracket")
        start, self.guess_method = initial_ad_start(history, interval_s)
        self.start_id = list(history)[start].frame_id
        self.guessed_start_id = self.start_id
        self.end_id: Optional[str] = None  # None while open

    @property
    def is_open(self) -> bool:
        return self.end_id is None

    def close(self, history: Sequence[FrameResult]):
        """Fix the end at the newest frame (the ad is over)."""
        if self.is_open and history:
            self.end_id = history[-1].frame_id

    def bounds(self, history: Sequence[FrameResult]) -> tuple[int, int]:
        """(start, end) indices into history, inclusive and clamped.

        An edge whose frame has aged out of history clamps to the oldest frame.
        """
        ids = [r.frame_id for r in history]
        start = ids.index(self.start_id) if self.start_id in ids else 0
        end = len(ids) - 1 if self.is_open else _index_or(ids, self.end_id, 0)
        return start, max(start, end)

    def frames(self, history: Sequence[FrameResult]) -> list[FrameResult]:
        start, end = self.bounds(history)
        return list(history)[start:end + 1]

    def nudge(self, history: Sequence[FrameResult], edge: str, delta: int):
        """Move one edge by `delta` frames, keeping start <= end within history.

        The end can only move once the range is closed; while the ad is still
        playing it tracks the newest frame.
        """
        frames = list(history)
        start, end = self.bounds(frames)
        if edge == EDGE_START:
            start = min(max(0, start + delta), end)
            self.start_id = frames[start].frame_id
        elif edge == EDGE_END:
            if self.is_open:
                return
            self.end_id = frames[min(max(start, end + delta), len(frames) - 1)].frame_id
        else:
            raise ValueError(f"unknown edge: {edge!r}")

    def move_nearer_edge(self, history: Sequence[FrameResult], frame_id: str):
        """Move whichever edge is nearer to `frame_id` onto it.

        A missed ad is one unbroken run, so a click inside it trims it and a
        click outside stretches it. While the range is open its end follows
        the newest frame, so the start always moves. A tie moves the start.

        Raises:
            ValueError: if the frame is no longer in history.
        """
        ids = [r.frame_id for r in history]
        if frame_id not in ids:
            raise ValueError(f"frame {frame_id!r} is not in the history")
        target = ids.index(frame_id)
        start, end = self.bounds(history)
        if self.is_open or abs(target - start) <= abs(target - end):
            self.start_id = frame_id
            if target > end:  # past a one-frame range: it moves bodily
                self.end_id = frame_id
        else:
            self.end_id = frame_id

    def start_moved_by(self, history: Sequence[FrameResult]) -> Optional[int]:
        """Frames between the guessed start and the final one (negative = earlier)."""
        ids = [r.frame_id for r in history]
        if self.guessed_start_id not in ids or self.start_id not in ids:
            return None
        return ids.index(self.start_id) - ids.index(self.guessed_start_id)


def _index_or(ids: list[str], frame_id: Optional[str], default: int) -> int:
    return ids.index(frame_id) if frame_id in ids else default
