"""HushApp in the sandbox: wiring, and proof that the real data is never touched.

Builds a real HushApp on Qt's offscreen platform. A fake "production"
directory stands in for the user's hush.db, screenshots and models; the
isolation test runs a whole sandbox session and checks that nothing in it
changed.
"""

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

from hush import sandbox  # noqa: E402
from hush.label_store import LabelStore  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402

from hush.sandbox import MUTED_TEXT, SOUND_ON_TEXT, SandboxPathError, SyntheticSource  # noqa: E402
from hush.remote_server import CMD_WRONG_MUTE  # noqa: E402
from hush.settings_dialog import KEY_ACTIVE_MODEL, KEY_SCREENSHOT_DIR  # noqa: E402
from hush.v2app import HushApp, enter_sandbox  # noqa: E402
from tests.fakes import make_fake_pipeline, make_jpeg_bytes  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def sandbox_parent(tmp_path, monkeypatch):
    """Make sandboxes under tmp_path instead of /tmp, so tests leave nothing behind."""
    parent = tmp_path / "tmp"
    parent.mkdir()
    monkeypatch.setattr(sandbox, "SANDBOX_PARENT", str(parent))
    return parent


@pytest.fixture
def production(tmp_path):
    """A fake real install: a database with an active model and labeled frames."""
    prod = tmp_path / "production"
    (prod / "screenshots").mkdir(parents=True)
    (prod / "models").mkdir()
    model = prod / "models" / "classifier.joblib"
    model.write_bytes(b"not really a model")
    store = LabelStore(str(prod / "hush.db"))
    store.set_setting(KEY_ACTIVE_MODEL, str(model))
    for i, label in enumerate(["ad", "content"]):
        shot = prod / "screenshots" / f"real{i}.jpg"
        shot.write_bytes(make_jpeg_bytes())
        store.set_label(store.add_screenshot(str(shot), f"2026-01-01T00:00:0{i}"), label)
    store.conn.close()
    return prod


def _snapshot(directory):
    """Every file under `directory`, with its bytes and modification time."""
    files = {}
    for dirpath, _, filenames in os.walk(directory):
        for name in filenames:
            path = os.path.join(dirpath, name)
            with open(path, "rb") as f:
                files[os.path.relpath(path, directory)] = (f.read(), os.stat(path).st_mtime_ns)
    return files


def _args(production):
    return SimpleNamespace(
        model=str(production / "models" / "missing.joblib"),
        db=str(production / "hush.db"), port=0, interval=2.0, bulk_interval=7,
        mute_delay=2, unmute_delay=3, history_size=150,
        screenshot_dir=str(production / "screenshots"), remote_port=None,
        models_dir=str(production / "models"), sandbox_dir=None, no_model=False,
    )


@pytest.fixture
def make_sandbox_app(qapp, production, sandbox_parent, monkeypatch):
    # Run from the production directory, as Hush is run from the repo, so a
    # write to a relative default like models/ or hush.db lands where the
    # isolation test can see it.
    monkeypatch.chdir(production)
    apps = []

    def make():
        args = _args(production)
        enter_sandbox(args)
        with patch("hush.v2app.HushServer") as server_cls:
            app = HushApp(args)
        server_cls.assert_not_called()
        # The fake model file can't load, so install the shared fake pipeline
        # the way _install_model would, writing into the sandbox.
        pipeline = make_fake_pipeline()
        pipeline.store = app._store
        pipeline.screenshot_dir = args.screenshot_dir
        pipeline.prediction_override = app._sandbox_prediction
        app._session.pipeline = pipeline
        apps.append(app)
        return app

    yield make
    for app in apps:
        app.close()


def _tick(app, n):
    for _ in range(n):
        app._server.tick()


class TestEnterSandbox:
    def test_moves_every_write_path_into_one_sandbox(self, production, sandbox_parent):
        args = _args(production)
        enter_sandbox(args)
        root = args.sandbox_dir
        assert os.path.dirname(root) == str(sandbox_parent)
        for path in (args.db, args.screenshot_dir, args.models_dir):
            assert path.startswith(root + os.sep)

    def test_starts_from_the_real_active_model(self, production, sandbox_parent):
        args = _args(production)
        enter_sandbox(args)
        assert args.model == str(production / "models" / "classifier.joblib")

    def test_refuses_when_a_path_would_escape(self, production, sandbox_parent):
        args = _args(production)
        real_paths = sandbox.SandboxPaths.create

        def leaky():
            paths = real_paths()
            return sandbox.SandboxPaths(paths.root, paths.db, str(production / "screenshots"),
                                        paths.models_dir)

        with patch("hush.v2app.SandboxPaths.create", side_effect=leaky):
            with pytest.raises(SandboxPathError):
                enter_sandbox(args)
        assert args.sandbox_dir is None


class TestSandboxApp:
    def test_uses_synthetic_frames_and_says_so(self, make_sandbox_app):
        app = make_sandbox_app()
        assert isinstance(app._server, SyntheticSource)
        assert "SANDBOX" in app.windowTitle()
        assert app.args.sandbox_dir in app.windowTitle()

    def test_forced_wrong_prediction_mutes_and_wrong_mute_fixes_it(self, make_sandbox_app):
        app = make_sandbox_app()
        app._sandbox_controls.predicted = "ad"  # true content, predicted ad
        _tick(app, 2)
        assert app._server.extension.muted

        app._session.fix_wrong_mute()

        assert not app._server.extension.muted
        assert app._session.last_correction.label == "content"

    def test_new_pipelines_get_the_override(self, make_sandbox_app):
        app = make_sandbox_app()
        app._session.pipeline = None
        with patch("hush.v2app.FramePipeline") as pipeline_cls:
            app._install_model({"extractor": "clip"}, "m.joblib")
        assert pipeline_cls.call_args.kwargs["prediction_override"] == app._sandbox_prediction

    def test_ignores_a_screenshot_folder_outside_the_sandbox(self, make_sandbox_app, production):
        app = make_sandbox_app()
        inside = app.args.screenshot_dir
        app._apply_settings({KEY_SCREENSHOT_DIR: str(production / "screenshots")})
        assert app.args.screenshot_dir == inside

    def test_closing_leaves_the_sandbox_directory(self, make_sandbox_app):
        app = make_sandbox_app()
        _tick(app, 1)
        app.close()
        assert os.path.isdir(app.args.sandbox_dir)


class TestSandboxBar:
    def test_only_in_the_sandbox(self, qapp, production, make_sandbox_app):
        assert make_sandbox_app()._sandbox_bar is not None
        args = _args(production)
        args.db = ":memory:"
        with patch("hush.v2app.HushServer"):
            normal = HushApp(args)
        try:
            assert normal._sandbox_bar is None
        finally:
            normal.close()

    def test_shows_where_it_writes(self, make_sandbox_app):
        app = make_sandbox_app()
        texts = [label.text() for label in app._sandbox_bar.findChildren(QLabel)]
        assert any("SANDBOX" in t and app.args.sandbox_dir in t for t in texts)

    def test_predicted_button_sets_the_next_prediction(self, make_sandbox_app):
        app = make_sandbox_app()
        app._sandbox_bar.predicted_buttons["ad"].click()
        _tick(app, 1)
        assert app._session.history[-1].pred_label == "ad"

    def test_true_button_sets_the_next_frame(self, make_sandbox_app):
        app = make_sandbox_app()
        app._sandbox_bar.truth_buttons["neither"].click()
        assert app._sandbox_controls.truth == "neither"

    def test_true_buttons_show_the_frames_picture(self, make_sandbox_app):
        app = make_sandbox_app()
        assert all(not b.icon().isNull() for b in app._sandbox_bar.truth_buttons.values())

    def test_mute_indicator_follows_hush(self, make_sandbox_app):
        app = make_sandbox_app()
        assert app._sandbox_bar.mute_label.text() == SOUND_ON_TEXT
        app._sandbox_bar.predicted_buttons["ad"].click()
        _tick(app, 2)
        assert app._sandbox_bar.mute_label.text() == MUTED_TEXT
        app._on_remote_command(CMD_WRONG_MUTE, {})
        assert app._sandbox_bar.mute_label.text() == SOUND_ON_TEXT

    def test_buttons_never_take_keyboard_focus(self, make_sandbox_app):
        bar = make_sandbox_app()._sandbox_bar
        for button in [*bar.truth_buttons.values(), *bar.predicted_buttons.values()]:
            assert button.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_a_sandbox_session_leaves_the_real_data_untouched(make_sandbox_app, production):
    before = _snapshot(production)
    app = make_sandbox_app()
    sandbox_shots = app.args.screenshot_dir

    # Monitor: a wrong mute, its fix, an undo, and a desktop relabel.
    app._sandbox_controls.predicted = "ad"
    _tick(app, 3)
    app._session.fix_wrong_mute()
    app._session.undo_correction()
    app._on_thumb_clicked(0, False)
    app._relabel_selected("ad")
    assert os.listdir(sandbox_shots)  # the session really wrote frames

    # Review: delete a frame.
    app._open_review()
    review = app._review
    review.reload()
    review._on_press(0, False, False)
    doomed = list(review._sel.selected)
    assert doomed and all(p.startswith(app.args.sandbox_dir) for p in doomed)
    review._delete_selected()
    review.close()

    # Retrain, with training stubbed to write a model where it's told.
    with patch("hush.v2app.TrainWorker") as worker_cls:
        app._retrain()
    model_out = worker_cls.call_args.kwargs["model_out"]
    assert model_out.startswith(app.args.sandbox_dir)
    with open(model_out, "wb") as f:
        f.write(b"sandbox model")
    app._on_retrain_finished(SimpleNamespace(model_path=model_out, cv_auc_mean=0.9))

    app.close()

    assert _snapshot(production) == before


def test_no_model_ignores_the_real_active_model(production, sandbox_parent):
    args = _args(production)
    args.no_model = True
    model = production / "models" / "real.joblib"
    model.parent.mkdir(exist_ok=True)
    model.write_bytes(b"model")
    LabelStore(args.db).set_setting(KEY_ACTIVE_MODEL, str(model))
    enter_sandbox(args)
    assert args.model != str(model)

