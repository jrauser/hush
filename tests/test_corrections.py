"""Tests for corrections.py: finding mute episodes and guessing ad starts."""

from collections import deque
from itertools import count

import numpy as np
import pytest

from hush.corrections import (
    EDGE_END, EDGE_START, GUESS_CHANGE_POINT, GUESS_FALLBACK,
    MissedAdRange, frames_for_seconds, guess_ad_start, initial_ad_start,
    last_mute_episode,
)
from hush.frame_pipeline import FrameResult

# ── last_mute_episode ─────────────────────────────────────────────────────────

_frame_numbers = count()  # unique frame ids across the module


def _frame(pred_label, action=None, muted=False):
    return FrameResult(
        path=f"/tmp/frame_{next(_frame_numbers):05d}.jpg",
        captured_at="",
        pred_label=pred_label,
        prob_ad=0.0,
        probs=[0.0, 0.0, 0.0],
        uncertain=False,
        fsm_action=action,
        muted=muted,
    )


def _history(*specs):
    """Build frames from (pred_label, fsm_action, muted_after) tuples."""
    return [_frame(*spec) for spec in specs]


C, A, N = "content", "ad", "neither"


class TestLastMuteEpisode:
    def test_no_mute_in_history(self):
        history = _history((C, None, False), (A, None, False), (C, None, False))
        assert last_mute_episode(history) is None

    def test_empty_history(self):
        assert last_mute_episode([]) is None

    def test_still_muted_runs_to_newest_frame(self):
        history = _history(
            (C, None, False), (C, None, False),
            (A, None, False), (A, "mute", True), (C, None, True), (C, None, True),
        )
        assert last_mute_episode(history) == history[2:]

    def test_fsm_unmute_ends_episode(self):
        history = _history(
            (C, None, False),
            (A, None, False), (A, "mute", True), (C, None, True), (C, None, True),
            (C, "unmute", False), (C, None, False),
        )
        assert last_mute_episode(history) == history[1:5]

    def test_manual_unmute_ends_episode(self):
        # The user unmuted after the mute frame; the FSM never issued 'unmute'.
        history = _history(
            (C, None, False),
            (A, None, False), (A, "mute", True), (A, None, False), (A, None, False),
        )
        assert last_mute_episode(history) == history[1:3]

    def test_newest_of_two_episodes_wins(self):
        history = _history(
            (A, None, False), (A, "mute", True), (C, "unmute", False),
            (C, None, False), (A, None, False), (A, "mute", True), (C, None, True),
        )
        assert last_mute_episode(history) == history[4:]

    def test_neither_breaks_the_triggering_streak(self):
        history = _history(
            (A, None, False), (N, None, False), (A, None, False), (A, "mute", True),
        )
        assert last_mute_episode(history) == history[2:]

    def test_streak_reaching_oldest_frame(self):
        history = _history((A, None, False), (A, "mute", True), (A, None, True))
        assert last_mute_episode(history) == history

    def test_manual_mute_is_not_an_episode(self):
        # Muted by the user: muted flags set, but no fsm_action.
        history = _history((C, None, False), (C, None, True), (C, None, True))
        assert last_mute_episode(history) is None


# ── guess_ad_start ────────────────────────────────────────────────────────────

FEATURE_DIM = 8
NOISE = 0.02


def _cluster(center_axis, n_frames, rng):
    """n_frames vectors near the unit vector along center_axis."""
    center = np.zeros(FEATURE_DIM)
    center[center_axis] = 1.0
    return center + NOISE * rng.standard_normal((n_frames, FEATURE_DIM))


def _game_then_ad(n_game, n_ad, rng):
    """Same-y game frames, then an ad that cuts between two different scenes."""
    game = _cluster(0, n_game, rng)
    scene_a = _cluster(1, n_ad, rng)
    scene_b = _cluster(2, n_ad, rng)
    ad = np.where((np.arange(n_ad) % 2 == 0)[:, None], scene_a, scene_b)
    return np.vstack([game, ad])


class TestGuessAdStart:
    def test_finds_boundary_between_game_and_ad(self):
        rng = np.random.default_rng(0)
        features = _game_then_ad(n_game=10, n_ad=6, rng=rng)
        assert guess_ad_start(features) == 10

    def test_scene_cuts_inside_ad_dont_move_boundary(self):
        rng = np.random.default_rng(1)
        features = _game_then_ad(n_game=6, n_ad=12, rng=rng)
        assert guess_ad_start(features) == 6

    def test_uniform_window_has_no_clear_boundary(self):
        rng = np.random.default_rng(2)
        features = _cluster(0, 20, rng)
        assert guess_ad_start(features) is None

    def test_window_too_short(self):
        rng = np.random.default_rng(3)
        features = _game_then_ad(n_game=2, n_ad=1, rng=rng)
        assert guess_ad_start(features, min_segment=2) is None

    def test_respects_min_segment(self):
        rng = np.random.default_rng(4)
        # Only one ad frame: the split can't isolate it with min_segment=2.
        features = _game_then_ad(n_game=10, n_ad=1, rng=rng)
        start = guess_ad_start(features, min_segment=2)
        assert start is None or 2 <= start <= len(features) - 2

    def test_scale_invariant(self):
        rng = np.random.default_rng(5)
        features = _game_then_ad(n_game=8, n_ad=6, rng=rng)
        assert guess_ad_start(features * 37.0) == guess_ad_start(features)

    def test_all_identical_frames(self):
        features = np.ones((10, FEATURE_DIM))
        assert guess_ad_start(features) is None


# ── MissedAdRange ─────────────────────────────────────────────────────────────

INTERVAL_S = 2.0
FALLBACK_FRAMES = 5  # MISSED_AD_FALLBACK_S / INTERVAL_S


def _frames_with_features(features):
    """Frames carrying the given feature vectors, each with a unique id."""
    frames = []
    for vec in features:
        frame = _frame(C)
        frame.features = vec
        frames.append(frame)
    return frames


def _uniform_history(n_frames, seed=0):
    rng = np.random.default_rng(seed)
    return _frames_with_features(_cluster(0, n_frames, rng))


def test_frames_for_seconds():
    assert frames_for_seconds(10, 2.0) == 5
    assert frames_for_seconds(1, 2.0) == 1  # never zero


class TestInitialAdStart:
    def test_uses_change_point_when_clear(self):
        history = _frames_with_features(
            _game_then_ad(n_game=12, n_ad=6, rng=np.random.default_rng(0)))
        assert initial_ad_start(history, INTERVAL_S) == (12, GUESS_CHANGE_POINT)

    def test_falls_back_to_fixed_lookback(self):
        history = _uniform_history(20)
        assert initial_ad_start(history, INTERVAL_S) == (20 - FALLBACK_FRAMES, GUESS_FALLBACK)

    def test_fallback_clamps_to_oldest(self):
        history = _uniform_history(3)
        assert initial_ad_start(history, INTERVAL_S) == (0, GUESS_FALLBACK)

    def test_looks_back_only_max_lookback(self):
        # A game/ad boundary older than 60 s (30 frames) is out of reach.
        features = _game_then_ad(n_game=5, n_ad=40, rng=np.random.default_rng(1))
        start, _ = initial_ad_start(_frames_with_features(features), INTERVAL_S)
        assert start >= 45 - 30

    def test_accepts_deque(self):
        history = deque(_uniform_history(10))
        assert initial_ad_start(history, INTERVAL_S)[1] == GUESS_FALLBACK


class TestMissedAdRange:
    def test_open_range_follows_newest_frame(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        assert rng.is_open
        history += _uniform_history(2, seed=9)
        assert rng.frames(history)[-1] is history[-1]
        assert rng.frames(history)[0] is history[15]

    def test_close_fixes_end(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        rng.close(history)
        newest = history[-1]
        history += _uniform_history(2, seed=9)
        assert rng.frames(history)[-1] is newest

    def test_nudge_start_and_clamp(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        rng.nudge(history, EDGE_START, -1)
        assert rng.bounds(history)[0] == 14
        for _ in range(30):
            rng.nudge(history, EDGE_START, -1)
        assert rng.bounds(history)[0] == 0
        for _ in range(30):
            rng.nudge(history, EDGE_START, 1)
        assert rng.bounds(history) == (19, 19)

    def test_end_locked_while_open(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        rng.nudge(history, EDGE_END, -1)
        assert rng.is_open

    def test_nudge_end_after_close(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        rng.close(history)
        rng.nudge(history, EDGE_END, -1)
        assert rng.bounds(history) == (15, 18)
        for _ in range(10):
            rng.nudge(history, EDGE_END, -1)
        assert rng.bounds(history) == (15, 15)  # never before the start

    def test_unknown_edge_rejected(self):
        history = _uniform_history(5)
        with pytest.raises(ValueError):
            MissedAdRange(history, INTERVAL_S).nudge(history, "middle", 1)

    def test_evicted_start_clamps_to_oldest(self):
        history = deque(_uniform_history(20), maxlen=20)
        rng = MissedAdRange(history, INTERVAL_S)
        history.extend(_uniform_history(18, seed=3))  # pushes the start out
        assert rng.bounds(history)[0] == 0

    def test_start_moved_by(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        assert rng.start_moved_by(history) == 0
        rng.nudge(history, EDGE_START, -1)
        rng.nudge(history, EDGE_START, -1)
        assert rng.start_moved_by(history) == -2

    def test_empty_history_rejected(self):
        with pytest.raises(ValueError):
            MissedAdRange([], INTERVAL_S)


def _closed_range(history, start, end):
    rng = MissedAdRange(history, INTERVAL_S)
    rng.close(history)
    rng.start_id, rng.end_id = history[start].frame_id, history[end].frame_id
    return rng


class TestMoveNearerEdge:
    def test_while_open_only_the_start_moves(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        rng.move_nearer_edge(history, history[18].frame_id)  # nearer the end
        assert rng.bounds(history) == (18, 19)
        assert rng.is_open

    def test_while_open_the_start_can_move_back(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        rng.move_nearer_edge(history, history[10].frame_id)
        assert rng.bounds(history) == (10, 19)

    def test_click_inside_near_the_start_trims_it(self):
        history = _uniform_history(20)
        rng = _closed_range(history, 4, 16)
        rng.move_nearer_edge(history, history[7].frame_id)
        assert rng.bounds(history) == (7, 16)

    def test_click_inside_near_the_end_trims_it(self):
        history = _uniform_history(20)
        rng = _closed_range(history, 4, 16)
        rng.move_nearer_edge(history, history[13].frame_id)
        assert rng.bounds(history) == (4, 13)

    def test_click_outside_stretches_the_nearer_edge(self):
        history = _uniform_history(20)
        rng = _closed_range(history, 4, 16)
        rng.move_nearer_edge(history, history[1].frame_id)
        assert rng.bounds(history) == (1, 16)
        rng.move_nearer_edge(history, history[18].frame_id)
        assert rng.bounds(history) == (1, 18)

    def test_a_tie_moves_the_start(self):
        history = _uniform_history(20)
        rng = _closed_range(history, 4, 16)
        rng.move_nearer_edge(history, history[10].frame_id)
        assert rng.bounds(history) == (10, 16)

    def test_a_one_frame_range_moves_bodily(self):
        history = _uniform_history(20)
        rng = _closed_range(history, 5, 5)
        rng.move_nearer_edge(history, history[9].frame_id)
        assert rng.bounds(history) == (9, 9)
        rng.move_nearer_edge(history, history[2].frame_id)
        assert rng.bounds(history) == (2, 9)

    def test_rejects_a_frame_no_longer_in_history(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        gone = history.pop(0)
        with pytest.raises(ValueError, match=gone.frame_id):
            rng.move_nearer_edge(history, gone.frame_id)

    def test_keeps_the_guess_for_logging(self):
        history = _uniform_history(20)
        rng = MissedAdRange(history, INTERVAL_S)
        rng.move_nearer_edge(history, history[12].frame_id)
        assert rng.start_moved_by(history) == 12 - 15
