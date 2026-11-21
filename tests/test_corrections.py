"""Tests for corrections.py: finding mute episodes and guessing ad starts."""

import numpy as np

from hush.corrections import guess_ad_start, last_mute_episode
from hush.frame_pipeline import FrameResult

# ── last_mute_episode ─────────────────────────────────────────────────────────


def _frame(pred_label, action=None, muted=False):
    return FrameResult(
        path=f"/tmp/{id(object())}.jpg",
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
