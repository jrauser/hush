"""Tests for how HushApp puts a model into service and tears down live state.

Calls the HushApp methods on a stand-in object holding only the attributes
they use, so no QApplication or widgets are needed.
"""

from collections import deque
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from hush.selection import SelectionManager
from hush.live_display import LiveDisplay
from hush.v2app import HushApp

MODEL_PATH = "models/new.joblib"


def _fake_pipeline(extractor="clip", muted=False):
    pipeline = MagicMock()
    pipeline.can_swap.side_effect = lambda b: b["extractor"] == extractor
    pipeline.fsm.muted = muted
    return pipeline


def _fake_app(pipeline=None, history=()):
    app = SimpleNamespace(
        _pipeline=pipeline,
        _history=deque(history),
        _server=MagicMock(),
        _store=MagicMock(),
        _pending_user_unmuted=True,
        _pending_user_muted=True,
        _missed_ad_muted=False,
        _sandbox_controls=None,
        _sel=SelectionManager(),
        _catch_up_timer=MagicMock(),
        _live_display=LiveDisplay(4),
        args=SimpleNamespace(screenshot_dir="shots", mute_delay=2, unmute_delay=3),
    )
    app._teardown_live = lambda: HushApp._teardown_live(app)
    return app


class TestInstallModel:
    def test_same_extractor_swaps_in_place(self):
        pipeline = _fake_pipeline("clip")
        app = _fake_app(pipeline, history=["frame"])
        bundle = {"extractor": "clip"}

        with patch("hush.v2app.FramePipeline") as new_pipeline:
            HushApp._install_model(app, bundle, MODEL_PATH)

        pipeline.swap_classifier.assert_called_once_with(bundle)
        new_pipeline.assert_not_called()
        assert app._pipeline is pipeline
        assert list(app._history) == ["frame"]
        pipeline.cleanup.assert_not_called()

    def test_different_extractor_rebuilds(self):
        old = _fake_pipeline("resnet50")
        app = _fake_app(old, history=["frame"])
        bundle = {"extractor": "clip"}

        with patch("hush.v2app.FramePipeline") as new_pipeline:
            HushApp._install_model(app, bundle, MODEL_PATH)

        old.swap_classifier.assert_not_called()
        old.cleanup.assert_called_once()
        assert app._pipeline is new_pipeline.return_value
        assert new_pipeline.call_args.kwargs["bundle"] is bundle
        assert len(app._history) == 0

    def test_first_load_builds_pipeline(self):
        app = _fake_app(None)
        with patch("hush.v2app.FramePipeline") as new_pipeline:
            HushApp._install_model(app, {"extractor": "clip"}, MODEL_PATH)
        assert app._pipeline is new_pipeline.return_value


class TestTeardownLive:
    def test_unmutes_if_muted(self):
        app = _fake_app(_fake_pipeline(muted=True))
        HushApp._teardown_live(app)
        app._server.unmute.assert_called_once()

    def test_leaves_audio_alone_if_unmuted(self):
        app = _fake_app(_fake_pipeline(muted=False))
        HushApp._teardown_live(app)
        app._server.unmute.assert_not_called()

    def test_removes_temp_frames_and_state(self):
        pipeline = _fake_pipeline()
        app = _fake_app(pipeline, history=["a", "b"])
        HushApp._teardown_live(app)
        assert pipeline.delete_temp_file.call_count == 2
        pipeline.cleanup.assert_called_once()
        assert app._pipeline is None
        assert len(app._history) == 0
        assert not app._pending_user_unmuted
        assert not app._pending_user_muted


def test_teardown_unmutes_a_missed_ad_mute_the_fsm_hasnt_seen():
    app = _fake_app(_fake_pipeline(muted=False))
    app._missed_ad_muted = True
    HushApp._teardown_live(app)
    app._server.unmute.assert_called_once()


def test_teardown_clears_the_selection():
    app = _fake_app(_fake_pipeline(), history=["a"])
    app._sel.select_all(["a"])
    HushApp._teardown_live(app)
    assert app._sel.count() == 0
