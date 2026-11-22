"""Tests for sandbox.py: the sandbox directory, its path guard, and synthetic frames."""

import io
import os
import shutil
from unittest.mock import patch

import pytest
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from hush import sandbox  # noqa: E402
from hush.frame_pipeline import LABEL_NAMES  # noqa: E402
from hush.sandbox import (  # noqa: E402
    FRAME_SIZE, MARGIN, SANDBOX_DIR_PREFIX, TILE_SIZE, WIDEST_NUMBER, SandboxControls,
    SandboxPathError, SandboxPaths, SyntheticSource, _number_font, _text_tile,
    check_sandbox_paths, render_frame, truth_tile,
)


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


class TestSandboxPaths:
    def test_creates_a_prefixed_directory_under_slash_tmp(self):
        paths = SandboxPaths.create()
        try:
            assert os.path.dirname(os.path.realpath(paths.root)) == os.path.realpath("/tmp")
            assert os.path.basename(paths.root).startswith(SANDBOX_DIR_PREFIX)
        finally:
            if os.path.basename(paths.root).startswith(SANDBOX_DIR_PREFIX):
                shutil.rmtree(paths.root)

    def test_every_path_is_inside_the_root(self, sandbox_parent):
        paths = SandboxPaths.create()
        check_sandbox_paths(paths.root, [paths.db, paths.screenshot_dir, paths.models_dir])
        assert os.path.isdir(paths.screenshot_dir)
        assert os.path.isdir(paths.models_dir)
        assert not os.path.exists(paths.db)  # LabelStore creates it

    def test_each_call_makes_a_new_directory(self, sandbox_parent):
        assert SandboxPaths.create().root != SandboxPaths.create().root


class TestCheckSandboxPaths:
    def test_rejects_a_root_outside_the_sandbox_parent(self, sandbox_parent, tmp_path):
        root = tmp_path / f"{SANDBOX_DIR_PREFIX}x"
        root.mkdir()
        with pytest.raises(SandboxPathError):
            check_sandbox_paths(str(root), [])

    def test_rejects_a_root_without_the_prefix(self, sandbox_parent):
        root = sandbox_parent / "something_else"
        root.mkdir()
        with pytest.raises(SandboxPathError):
            check_sandbox_paths(str(root), [])

    def test_rejects_a_path_outside_the_root(self, sandbox_parent):
        root = SandboxPaths.create().root
        with pytest.raises(SandboxPathError, match="hush.db"):
            check_sandbox_paths(root, ["hush.db"])

    def test_rejects_a_path_that_escapes_with_dotdot(self, sandbox_parent):
        root = SandboxPaths.create().root
        with pytest.raises(SandboxPathError):
            check_sandbox_paths(root, [os.path.join(root, "..", "hush.db")])

    def test_rejects_a_path_that_escapes_through_a_symlink(self, sandbox_parent, tmp_path):
        root = SandboxPaths.create().root
        real = tmp_path / "real_screenshots"
        real.mkdir()
        link = os.path.join(root, "screenshots_link")
        os.symlink(real, link)
        with pytest.raises(SandboxPathError):
            check_sandbox_paths(root, [link])

    def test_rejects_a_sibling_whose_name_starts_with_the_root(self, sandbox_parent):
        root = SandboxPaths.create().root
        with pytest.raises(SandboxPathError):
            check_sandbox_paths(root, [root + "_evil/hush.db"])


class TestRenderFrame:
    def test_is_a_jpeg_of_the_frame_size(self):
        img = Image.open(io.BytesIO(render_frame(1, "content")))
        assert img.format == "JPEG"
        assert img.size == FRAME_SIZE

    def test_the_true_label_changes_the_image(self):
        frames = {render_frame(1, label) for label in LABEL_NAMES}
        assert len(frames) == len(LABEL_NAMES)

    def test_the_number_changes_the_image(self):
        assert render_frame(1, "content") != render_frame(2, "content")


class TestTruthTile:
    @pytest.mark.parametrize("label", LABEL_NAMES)
    def test_is_a_square_picture_that_isnt_blank(self, label):
        tile = truth_tile(label)
        assert tile.mode == "RGBA"
        assert tile.size == (TILE_SIZE, TILE_SIZE)
        assert tile.getbbox() is not None  # something is drawn

    def test_every_label_looks_different(self):
        tiles = {truth_tile(label).tobytes() for label in LABEL_NAMES}
        assert len(tiles) == len(LABEL_NAMES)

    def test_without_an_emoji_font_the_label_is_written(self):
        with patch("hush.sandbox._emoji_font", return_value=None):
            truth_tile.cache_clear()
            try:
                assert truth_tile("ad").tobytes() == _text_tile("ad", TILE_SIZE).tobytes()
            finally:
                truth_tile.cache_clear()


class TestSyntheticSource:
    def _source(self):
        frames = []
        controls = SandboxControls()
        return SyntheticSource(controls, on_frame=frames.append), controls, frames

    def test_is_always_connected(self, qapp):
        source, _, _ = self._source()
        assert source.extension.connected

    def test_start_reports_a_connection(self, qapp):
        connections = []
        source = SyntheticSource(SandboxControls(), on_frame=lambda fd: None,
                                 on_connection_change=connections.append)
        source.start()
        assert connections == [True]

    def test_each_frame_follows_the_controls_at_that_moment(self, qapp):
        source, controls, frames = self._source()
        source.tick()
        controls.truth, controls.predicted = "ad", "content"
        source.tick()
        assert frames[0].image_bytes == render_frame(1, "content")
        assert frames[1].image_bytes == render_frame(2, "ad")

    def test_active_mode_runs_the_timer_and_idle_stops_it(self, qapp):
        source, _, _ = self._source()
        source.set_mode("active", interval_sec=0.5)
        assert source._timer.isActive()
        assert source._timer.interval() == 500
        source.set_mode("idle")
        assert not source._timer.isActive()

    def test_mute_and_unmute_set_the_extension_state(self, qapp):
        source, _, _ = self._source()
        source.mute()
        assert source.extension.muted
        source.unmute()
        assert not source.extension.muted


class TestNumberFont:
    def test_widest_number_fits_the_left_half(self):
        font = _number_font()
        assert font.getlength(WIDEST_NUMBER) <= FRAME_SIZE[0] // 2 - 2 * MARGIN
        assert font.size <= TILE_SIZE
