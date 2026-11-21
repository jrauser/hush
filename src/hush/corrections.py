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
