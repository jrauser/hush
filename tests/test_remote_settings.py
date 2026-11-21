"""Tests for turning the phone remote on, off, and onto another port live."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from hush.settings_dialog import (
    DEFAULT_REMOTE_PORT, KEY_REMOTE_ENABLED, KEY_REMOTE_PORT, setting_is_true,
)
from hush.v2app import HushApp


class FakeApp:
    _sync_remote = HushApp._sync_remote
    _remote_status_text = HushApp._remote_status_text

    def __init__(self, cli_port=None, **settings):
        self.args = SimpleNamespace(remote_port=cli_port)
        self.settings = {k: str(v) for k, v in settings.items()}
        self._store = SimpleNamespace(get_setting=lambda k, d=None: self.settings.get(k, d))
        self._bridge = MagicMock()
        self._remote = None
        self._publish_remote = MagicMock()


@pytest.fixture
def remote_server_cls():
    with patch("hush.v2app.RemoteServer") as cls:
        cls.side_effect = lambda port, on_command: MagicMock(port=port, failed=False)
        yield cls


class TestSyncRemote:
    def test_off_by_default(self, remote_server_cls):
        app = FakeApp()
        app._sync_remote()
        assert app._remote is None

    def test_enabling_starts_on_default_port(self, remote_server_cls):
        app = FakeApp(**{KEY_REMOTE_ENABLED: True})
        app._sync_remote()
        assert app._remote.port == DEFAULT_REMOTE_PORT
        app._remote.start.assert_called_once()

    def test_disabling_stops(self, remote_server_cls):
        app = FakeApp(**{KEY_REMOTE_ENABLED: True})
        app._sync_remote()
        running = app._remote

        app.settings[KEY_REMOTE_ENABLED] = str(False)
        app._sync_remote()

        running.stop.assert_called_once()
        assert app._remote is None

    def test_port_change_restarts(self, remote_server_cls):
        app = FakeApp(**{KEY_REMOTE_ENABLED: True})
        app._sync_remote()
        old = app._remote

        app.settings[KEY_REMOTE_PORT] = "6000"
        app._sync_remote()

        old.stop.assert_called_once()
        assert app._remote.port == 6000

    def test_unchanged_settings_leave_server_alone(self, remote_server_cls):
        app = FakeApp(**{KEY_REMOTE_ENABLED: True})
        app._sync_remote()
        running = app._remote
        app._sync_remote()
        assert app._remote is running
        running.stop.assert_not_called()

    def test_cli_flag_wins(self, remote_server_cls):
        app = FakeApp(cli_port=7000)
        app._sync_remote()
        assert app._remote.port == 7000


class TestStatusText:
    def test_shows_url_when_running(self, remote_server_cls, monkeypatch):
        monkeypatch.setattr("socket.gethostname", lambda: "laptop")
        app = FakeApp(**{KEY_REMOTE_ENABLED: True})
        app._sync_remote()
        assert "http://laptop.local:5150" in app._remote_status_text()

    def test_reports_unavailable_port(self, remote_server_cls):
        app = FakeApp(**{KEY_REMOTE_ENABLED: True})
        app._sync_remote()
        app._remote.failed = True
        assert "unavailable" in app._remote_status_text()

    def test_empty_when_off(self):
        assert FakeApp()._remote_status_text() == ""


@pytest.mark.parametrize("stored, expected", [
    ("True", True), ("False", False), ("", False), (None, False), (True, True),
])
def test_setting_is_true(stored, expected):
    assert setting_is_true(stored) is expected
