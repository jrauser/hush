"""Phone remote — a LAN-facing web page for correcting the live monitor.

Runs its own uvicorn server on a background thread, separate from
HushServer: HushServer stays bound to localhost, and this is the only thing
reachable from other devices, and only when enabled.

Threading contract:
* Reads: the GUI thread calls publish() with an immutable RemoteSnapshot
  after each state change. Request handlers only read the latest snapshot.
* Writes: each POST is validated here, then handed to on_command(name, args).
  The app forwards that to the GUI thread (a Qt signal), which runs the same
  code as the equivalent desktop action. Handlers reply at once; the page
  sees the outcome on its next poll.
"""

import asyncio
import logging
import os
import socket
import threading
from dataclasses import dataclass, field
from importlib import resources
from typing import Callable, Literal, Mapping, Optional, Sequence

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from hush.corrections import MissedAdRange
from hush.frame_pipeline import CorrectionRecord, FrameResult

logger = logging.getLogger(__name__)

# Commands passed to on_command
CMD_WRONG_MUTE = "wrong_mute"
CMD_UNDO = "undo"
CMD_PAUSE = "pause"
CMD_RELABEL = "relabel"
CMD_MISSED_AD_START = "missed_ad_start"
CMD_MISSED_AD_END = "missed_ad_end"
CMD_MISSED_AD_NUDGE = "missed_ad_nudge"
CMD_MISSED_AD_MARK = "missed_ad_mark"
CMD_MISSED_AD_CANCEL = "missed_ad_cancel"
CMD_RETRAIN = "retrain"

TRAINING_IDLE = "idle"
TRAINING_RUNNING = "running"
TRAINING_DONE = "done"
TRAINING_FAILED = "failed"

STATUS_STARTING = "STARTING"
SHUTDOWN_TIMEOUT_S = 2.0
PAGE_RESOURCE = "remote_page.html"
LISTEN_ALL_INTERFACES = "0.0.0.0"
MDNS_SUFFIX = ".local"

Label = Literal["ad", "content", "neither", "ignore"]
Edge = Literal["start", "end"]  # corrections.EDGE_START / EDGE_END


# ── Snapshot ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class RemoteFrame:
    frame_id: str
    label: str
    prob_ad: float
    uncertain: bool
    relabeled: bool


@dataclass(frozen=True)
class RemoteAction:
    """The most recent undoable phone action."""
    label: str
    frame_ids: tuple[str, ...]


@dataclass(frozen=True)
class RemoteMissedAd:
    """The missed-ad range being bracketed, as the phone shows it."""
    is_open: bool          # still playing: the end follows the newest frame
    start_id: str
    end_id: str
    n_frames: int
    seconds: float
    # The frames just outside each edge, so the phone can show the boundary
    # as a pair. None when there is no such frame in history (or, for the
    # end, while the ad is still playing).
    before_start_id: Optional[str] = None
    after_end_id: Optional[str] = None


@dataclass(frozen=True)
class RemoteTraining:
    state: str = TRAINING_IDLE
    text: str = ""


@dataclass(frozen=True)
class RemoteSnapshot:
    """Everything the phone page shows, captured at one moment."""
    status: str                      # a status key, e.g. "MUTED"
    status_text: str                 # human-readable, e.g. "WAITING FOR EXTENSION"
    can_fix_mute: bool               # is there an uncorrected mute episode?
    frames: tuple[RemoteFrame, ...] = ()   # newest first
    last_action: Optional[RemoteAction] = None
    missed_ad: Optional[RemoteMissedAd] = None
    can_start_missed_ad: bool = False  # no missed ad open, and Hush hasn't muted
    training: RemoteTraining = RemoteTraining()
    # frame_id -> file path; used to serve thumbnails, never sent to clients.
    thumb_paths: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_monitor(
        cls,
        status: str,
        status_text: str,
        history: Sequence[FrameResult],
        last_correction: Optional[CorrectionRecord],
        can_fix_mute: bool,
        missed_ad: Optional[MissedAdRange] = None,
        interval_s: float = 0.0,
        can_start_missed_ad: bool = False,
        training: RemoteTraining = RemoteTraining(),
    ) -> "RemoteSnapshot":
        newest_first = list(reversed(history))
        frames = tuple(
            RemoteFrame(
                frame_id=r.frame_id,
                label=r.display_label,
                prob_ad=round(r.prob_ad, 3),
                uncertain=r.uncertain and not r.relabeled,
                relabeled=r.relabeled,
            )
            for r in newest_first
        )
        last_action = None
        if last_correction is not None:
            last_action = RemoteAction(
                label=last_correction.label,
                frame_ids=tuple(r.frame_id for r in last_correction.frames),
            )
        return cls(
            status=status,
            status_text=status_text,
            can_fix_mute=can_fix_mute,
            frames=frames,
            last_action=last_action,
            missed_ad=_remote_missed_ad(missed_ad, history, interval_s),
            can_start_missed_ad=can_start_missed_ad,
            training=training,
            thumb_paths={r.frame_id: r.path for r in newest_first},
        )

    def to_json(self) -> dict:
        return {
            "status": self.status,
            "status_text": self.status_text,
            "can_fix_mute": self.can_fix_mute,
            "frames": [vars(f) for f in self.frames],
            "last_action": (
                {"label": self.last_action.label,
                 "frame_ids": list(self.last_action.frame_ids)}
                if self.last_action else None
            ),
            "missed_ad": vars(self.missed_ad) if self.missed_ad else None,
            "can_start_missed_ad": self.can_start_missed_ad,
            "training": vars(self.training),
        }


def _remote_missed_ad(
    rng: Optional[MissedAdRange], history: Sequence[FrameResult], interval_s: float,
) -> Optional[RemoteMissedAd]:
    if rng is None or not history:
        return None
    ids = [r.frame_id for r in history]
    start, end = rng.bounds(history)
    n_frames = end - start + 1
    return RemoteMissedAd(
        is_open=rng.is_open,
        start_id=ids[start],
        end_id=ids[end],
        n_frames=n_frames,
        seconds=round(n_frames * interval_s, 1),
        before_start_id=ids[start - 1] if start > 0 else None,
        after_end_id=ids[end + 1] if end + 1 < len(ids) and not rng.is_open else None,
    )


INITIAL_SNAPSHOT = RemoteSnapshot(
    status=STATUS_STARTING, status_text=STATUS_STARTING, can_fix_mute=False,
)


class RelabelRequest(BaseModel):
    frame_id: str
    label: Label


class NudgeRequest(BaseModel):
    edge: Edge
    delta: Literal[-1, 1]


def remote_port_to_use(cli_port: Optional[int], enabled: bool, port: int) -> Optional[int]:
    """The port the remote should listen on, or None for off.

    A --remote-port flag wins over the settings; 0 there means off.
    """
    if cli_port is not None:
        return cli_port or None
    return port if enabled else None


def remote_url(port: int) -> str:
    """The URL a phone on the same network should open."""
    host = socket.gethostname()
    if not host.endswith(MDNS_SUFFIX):
        host += MDNS_SUFFIX
    return f"http://{host}:{port}"


def load_page() -> str:
    return resources.files("hush").joinpath(PAGE_RESOURCE).read_text(encoding="utf-8")


# ── Server ────────────────────────────────────────────────────────────────────

class RemoteServer:
    """Serves the phone page and its JSON API."""

    def __init__(self, port: int, on_command: Callable[[str, dict], None],
                 page_html: Optional[str] = None):
        self.port = port
        self._on_command = on_command
        self._page_html = page_html if page_html is not None else load_page()
        self._snapshot = INITIAL_SNAPSHOT
        self._server: Optional[uvicorn.Server] = None
        self._thread: Optional[threading.Thread] = None
        self.failed = False  # couldn't bind the port
        self.app = self._create_app()

    def publish(self, snapshot: RemoteSnapshot):
        """Make a new snapshot visible to requests. Thread-safe (one assignment)."""
        self._snapshot = snapshot

    def _create_app(self) -> FastAPI:
        app = FastAPI(title="Hush remote", docs_url=None, redoc_url=None,
                      openapi_url=None)

        @app.get("/", response_class=HTMLResponse)
        def page():
            return self._page_html

        @app.get("/api/state")
        def state():
            return self._snapshot.to_json()

        @app.get("/thumb/{frame_id}")
        def thumb(frame_id: str):
            # Only frames in the snapshot are servable, so a request can never
            # name an arbitrary path. The file can still vanish (evicted) or
            # move (relabeled) between snapshots.
            path = self._snapshot.thumb_paths.get(frame_id)
            if path is None or not os.path.isfile(path):
                raise HTTPException(status_code=404)
            return FileResponse(path, media_type="image/jpeg")

        @app.post("/api/wrong-mute")
        def wrong_mute():
            return self._command(CMD_WRONG_MUTE)

        @app.post("/api/undo")
        def undo():
            return self._command(CMD_UNDO)

        @app.post("/api/pause")
        def pause():
            return self._command(CMD_PAUSE)

        @app.post("/api/relabel")
        def relabel(req: RelabelRequest):
            if req.frame_id not in self._snapshot.thumb_paths:
                raise HTTPException(status_code=400, detail="unknown frame")
            return self._command(CMD_RELABEL, frame_id=req.frame_id, label=req.label)

        @app.post("/api/missed-ad/start")
        def missed_ad_start():
            return self._command(CMD_MISSED_AD_START)

        @app.post("/api/missed-ad/end")
        def missed_ad_end():
            return self._command(CMD_MISSED_AD_END)

        @app.post("/api/missed-ad/nudge")
        def missed_ad_nudge(req: NudgeRequest):
            return self._command(CMD_MISSED_AD_NUDGE, edge=req.edge, delta=req.delta)

        @app.post("/api/missed-ad/mark")
        def missed_ad_mark():
            return self._command(CMD_MISSED_AD_MARK)

        @app.post("/api/missed-ad/cancel")
        def missed_ad_cancel():
            return self._command(CMD_MISSED_AD_CANCEL)

        @app.post("/api/retrain")
        def retrain():
            return self._command(CMD_RETRAIN)

        return app

    def _command(self, name: str, **args) -> dict:
        logger.info("Remote command: %s%s", name, f" {args}" if args else "")
        self._on_command(name, args)
        return {"ok": True}

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self):
        """Serve in a background daemon thread."""
        # Build the server here, not in the thread, so stop() works even if
        # it's called before the thread gets going.
        config = uvicorn.Config(
            self.app, host=LISTEN_ALL_INTERFACES, port=self.port,
            log_level="warning", loop="asyncio",
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._run, name="hush-remote", daemon=True)
        self._thread.start()

    def _run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        logger.info("Phone remote starting at %s", remote_url(self.port))
        try:
            loop.run_until_complete(self._server.serve())
        except SystemExit:
            # uvicorn exits this way when it can't bind; the rest of the app
            # keeps running without the remote.
            self.failed = True
            logger.error("Phone remote could not start on port %d", self.port)
        finally:
            loop.close()

    def stop(self):
        """Shut down and wait briefly, so the port is free to reuse."""
        if self._server:
            self._server.should_exit = True
        if self._thread:
            self._thread.join(timeout=SHUTDOWN_TIMEOUT_S)
