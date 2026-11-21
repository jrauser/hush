"""Tests for the phone remote's HTTP API and page (remote_server.py)."""

import re

import pytest
from fastapi.testclient import TestClient

from hush.frame_pipeline import CorrectionRecord, FrameResult
from hush.remote_server import (
    CMD_PAUSE, CMD_RELABEL, CMD_UNDO, CMD_WRONG_MUTE, STATUS_STARTING,
    RemoteServer, RemoteSnapshot, load_page, remote_port_to_use, remote_url,
)


def _frame(path, pred_label="content", relabeled=False, user_label=None,
           prob_ad=0.1, uncertain=False):
    return FrameResult(
        path=path, captured_at="", pred_label=pred_label, prob_ad=prob_ad,
        probs=[prob_ad, 1 - prob_ad, 0.0], uncertain=uncertain, fsm_action=None,
        relabeled=relabeled, user_label=user_label,
    )


@pytest.fixture
def commands():
    return []


@pytest.fixture
def server(commands):
    return RemoteServer(
        port=0, page_html="<html>page</html>",
        on_command=lambda name, args: commands.append((name, args)),
    )


@pytest.fixture
def client(server):
    return TestClient(server.app)


@pytest.fixture
def jpeg(tmp_path):
    path = tmp_path / "20261121_120000_000001.jpg"
    path.write_bytes(b"\xff\xd8 fake jpeg")
    return path


def _publish(server, *frames, last_correction=None, can_fix_mute=False):
    server.publish(RemoteSnapshot.from_monitor(
        status="MUTED", status_text="MUTED", history=list(frames),
        last_correction=last_correction, can_fix_mute=can_fix_mute,
    ))


class TestSnapshot:
    def test_frames_newest_first_with_display_labels(self):
        older = _frame("/x/a.jpg", pred_label="ad")
        newer = _frame("/x/b.jpg", pred_label="ad", relabeled=True, user_label="content")
        snap = RemoteSnapshot.from_monitor("LIVE", "LIVE", [older, newer], None, False)
        assert [f.frame_id for f in snap.frames] == ["b.jpg", "a.jpg"]
        assert [f.label for f in snap.frames] == ["content", "ad"]

    def test_relabeled_frames_are_not_uncertain(self):
        frame = _frame("/x/a.jpg", uncertain=True, relabeled=True, user_label="ad")
        snap = RemoteSnapshot.from_monitor("LIVE", "LIVE", [frame], None, False)
        assert snap.frames[0].uncertain is False

    def test_last_action_from_correction_record(self):
        frames = (_frame("/x/a.jpg"), _frame("/x/b.jpg"))
        record = CorrectionRecord("content", frames, (None, None))
        snap = RemoteSnapshot.from_monitor("LIVE", "LIVE", list(frames), record, True)
        assert snap.last_action.label == "content"
        assert snap.last_action.frame_ids == ("a.jpg", "b.jpg")

    def test_json_omits_file_paths(self):
        snap = RemoteSnapshot.from_monitor(
            "LIVE", "LIVE", [_frame("/secret/dir/a.jpg")], None, False)
        assert "/secret/dir" not in str(snap.to_json())


class TestState:
    def test_initial_state(self, client):
        assert client.get("/api/state").json()["status"] == STATUS_STARTING

    def test_reflects_published_snapshot(self, server, client):
        _publish(server, _frame("/x/a.jpg"), can_fix_mute=True)
        state = client.get("/api/state").json()
        assert state["status"] == "MUTED"
        assert state["can_fix_mute"] is True
        assert state["frames"][0]["frame_id"] == "a.jpg"
        assert state["last_action"] is None


class TestThumbs:
    def test_serves_frame_in_snapshot(self, server, client, jpeg):
        _publish(server, _frame(str(jpeg)))
        resp = client.get(f"/thumb/{jpeg.name}")
        assert resp.status_code == 200
        assert resp.content == jpeg.read_bytes()
        assert resp.headers["content-type"] == "image/jpeg"

    def test_unknown_frame_is_404(self, server, client, jpeg):
        _publish(server, _frame(str(jpeg)))
        assert client.get("/thumb/other.jpg").status_code == 404

    def test_cannot_name_arbitrary_paths(self, server, client, jpeg):
        _publish(server, _frame(str(jpeg)))
        assert client.get("/thumb/..%2F..%2Fetc%2Fpasswd").status_code == 404

    def test_vanished_file_is_404(self, server, client, jpeg):
        _publish(server, _frame(str(jpeg)))
        jpeg.unlink()
        assert client.get(f"/thumb/{jpeg.name}").status_code == 404


class TestCommands:
    @pytest.mark.parametrize("path, name", [
        ("/api/wrong-mute", CMD_WRONG_MUTE),
        ("/api/undo", CMD_UNDO),
        ("/api/pause", CMD_PAUSE),
    ])
    def test_simple_commands(self, client, commands, path, name):
        assert client.post(path).json() == {"ok": True}
        assert commands == [(name, {})]

    def test_relabel(self, server, client, commands):
        _publish(server, _frame("/x/a.jpg"))
        resp = client.post("/api/relabel", json={"frame_id": "a.jpg", "label": "ad"})
        assert resp.status_code == 200
        assert commands == [(CMD_RELABEL, {"frame_id": "a.jpg", "label": "ad"})]

    def test_relabel_rejects_bad_label(self, server, client, commands):
        _publish(server, _frame("/x/a.jpg"))
        resp = client.post("/api/relabel", json={"frame_id": "a.jpg", "label": "bogus"})
        assert resp.status_code == 422
        assert commands == []

    def test_relabel_rejects_unknown_frame(self, server, client, commands):
        _publish(server, _frame("/x/a.jpg"))
        resp = client.post("/api/relabel", json={"frame_id": "zzz.jpg", "label": "ad"})
        assert resp.status_code == 400
        assert commands == []

    def test_get_does_not_run_commands(self, client, commands):
        assert client.get("/api/wrong-mute").status_code == 405
        assert commands == []


class TestPage:
    def test_serves_page(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "page" in resp.text

    def test_real_page_loads(self):
        assert "<title>Hush remote</title>" in load_page()

    def test_no_ad_blocker_bait(self):
        """Mobile ad blockers hide elements whose class or id contains "ad"."""
        page = load_page()
        names = []
        for attr_value in re.findall(r'(?:class|id)="([^"]*)"', page):
            names.extend(attr_value.split())
        names.extend(re.findall(r'classList\.(?:add|remove|toggle)\("([^"]+)"', page))
        names.extend(re.findall(r'lbl-[a-z]+', page))
        bait = [n for n in names if re.search(r"(^|[-_])ads?($|[-_])", n)]
        assert bait == []


def test_remote_url_uses_mdns_name(monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "laptop")
    assert remote_url(5150) == "http://laptop.local:5150"


def test_remote_url_keeps_existing_local_suffix(monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "laptop.local")
    assert remote_url(5150) == "http://laptop.local:5150"


class TestRemotePortToUse:
    def test_off_by_default(self):
        assert remote_port_to_use(cli_port=None, enabled=False, port=5150) is None

    def test_enabled_uses_setting_port(self):
        assert remote_port_to_use(cli_port=None, enabled=True, port=6000) == 6000

    def test_cli_port_overrides_settings(self):
        assert remote_port_to_use(cli_port=7000, enabled=False, port=5150) == 7000

    def test_cli_zero_turns_it_off(self):
        assert remote_port_to_use(cli_port=0, enabled=True, port=5150) is None


def test_stop_before_thread_runs_is_safe():
    server = RemoteServer(port=0, page_html="", on_command=lambda n, a: None)
    server.stop()  # never started: nothing to do, must not raise
