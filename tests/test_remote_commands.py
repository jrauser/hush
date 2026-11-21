"""Tests for HushApp's phone-remote command handlers.

Runs the real handler methods on a stand-in class with only the state they
use, so no QApplication or widgets are needed. The pipeline is the shared
fake (real FSM and storage, fake classifier).
"""

from collections import deque
from unittest.mock import MagicMock

import numpy as np
import pytest

from hush.remote_server import CMD_RELABEL, CMD_UNDO, CMD_WRONG_MUTE
from hush.v2app import MODE_BULK, MODE_LIVE, HushApp
from tests.fakes import make_fake_pipeline, make_jpeg_bytes

AD = [0.95, 0.03, 0.02]
CONTENT = [0.03, 0.95, 0.02]


class FakeApp:
    """Borrows HushApp's handlers; everything else is a stub."""
    _on_remote_command = HushApp._on_remote_command
    _uncorrected_mute_episode = HushApp._uncorrected_mute_episode
    _remote_wrong_mute = HushApp._remote_wrong_mute
    _remote_undo = HushApp._remote_undo
    _remote_relabel = HushApp._remote_relabel

    def __init__(self, pipeline):
        self._pipeline = pipeline
        self._history = deque()
        self._server = MagicMock()
        self._mode = MODE_LIVE
        self._pending_user_unmuted = False
        self._last_correction = None
        self._corrected_mute_id = None
        self._render_grid = MagicMock()
        self._update_status = MagicMock()
        self._remote_pause = MagicMock()

    def feed(self, *probs_per_frame):
        """Run frames through the pipeline into the history."""
        for probs in probs_per_frame:
            self._pipeline._clf.predict_proba.return_value = np.array([probs])
            self._history.append(self._pipeline.process_frame(make_jpeg_bytes()))
        return list(self._history)


@pytest.fixture
def app():
    return FakeApp(make_fake_pipeline(mute_delay=2, unmute_delay=3))


class TestWrongMute:
    def test_while_muted_unmutes_and_relabels_episode(self, app):
        frames = app.feed(CONTENT, CONTENT, AD, AD, AD)
        assert app._pipeline.fsm.muted

        app._on_remote_command(CMD_WRONG_MUTE, {})

        app._server.unmute.assert_called_once()
        assert app._pending_user_unmuted
        assert [f.relabeled for f in frames] == [False, False, True, True, True]
        assert all(f.user_label == "content" for f in frames[2:])
        assert app._pipeline.store.get_by_filename(frames[2].path)["label"] == "content"

    def test_after_fsm_unmuted_relabels_without_unmuting(self, app):
        frames = app.feed(AD, AD, CONTENT, CONTENT, CONTENT, CONTENT)
        assert not app._pipeline.fsm.muted

        app._on_remote_command(CMD_WRONG_MUTE, {})

        app._server.unmute.assert_not_called()
        assert not app._pending_user_unmuted
        # The ad streak plus the frames while muted; not the unmute frame or later.
        assert [f.relabeled for f in frames] == [True, True, True, True, False, False]

    def test_second_press_is_noop(self, app):
        app.feed(AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        first = app._last_correction

        app._on_remote_command(CMD_WRONG_MUTE, {})

        assert app._last_correction is first
        assert app._server.unmute.call_count == 1

    def test_no_episode_does_nothing(self, app):
        app.feed(CONTENT, CONTENT)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert app._last_correction is None
        app._server.unmute.assert_not_called()

    def test_new_mute_after_correction_can_be_fixed(self, app):
        app.feed(AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})
        app._pending_user_unmuted = False
        # The FSM sits in override until a content run, then a new ad mutes.
        app.feed(CONTENT, CONTENT, CONTENT, AD, AD)
        assert app._uncorrected_mute_episode() is not None


class TestUndo:
    def test_undo_wrong_mute(self, app):
        frames = app.feed(CONTENT, AD, AD)
        app._on_remote_command(CMD_WRONG_MUTE, {})

        app._on_remote_command(CMD_UNDO, {})

        assert not any(f.relabeled for f in frames)
        assert app._last_correction is None
        # The episode can be corrected again.
        assert app._uncorrected_mute_episode() is not None

    def test_undo_with_nothing_to_undo(self, app):
        app.feed(CONTENT)
        app._on_remote_command(CMD_UNDO, {})
        assert app._last_correction is None


class TestRelabel:
    def test_relabels_frame_by_id(self, app):
        frames = app.feed(CONTENT, CONTENT)
        app._on_remote_command(CMD_RELABEL, {"frame_id": frames[0].frame_id, "label": "ad"})
        assert frames[0].user_label == "ad"
        assert app._last_correction.frames == (frames[0],)

    def test_unknown_frame_is_ignored(self, app):
        app.feed(CONTENT)
        app._on_remote_command(CMD_RELABEL, {"frame_id": "gone.jpg", "label": "ad"})
        assert app._last_correction is None


class TestDispatch:
    def test_refreshes_ui_after_command(self, app):
        app.feed(CONTENT)
        app._on_remote_command(CMD_UNDO, {})
        app._render_grid.assert_called_once()
        app._update_status.assert_called_once()

    def test_ignored_outside_live_mode(self, app):
        app.feed(AD, AD)
        app._mode = MODE_BULK
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert app._last_correction is None

    def test_unknown_command_ignored(self, app):
        app._on_remote_command("explode", {})
        app._render_grid.assert_not_called()
