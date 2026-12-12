"""Hush v2 Desktop App — PyQt6 GUI with Live Monitor and Bulk Capture views.

Entry point: python -m hush.v2app

Launches the FastAPI server in a background thread, connects to the Chrome
extension, and provides two modes:
  - Live Monitoring: real-time frame classification and mute/unmute control
  - Bulk Capture: paginated labeling grid for training data
"""

import argparse
import logging
import math
import os
import signal
import sys
import time
from collections import deque
from typing import Callable, Optional

from PyQt6.QtCore import (
    Qt, QTimer, QPoint, QEasingCurve, QPropertyAnimation, QAbstractAnimation,
    pyqtSignal, QObject,
)
from PyQt6.QtGui import QPixmap, QPixmapCache, QFont, QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStatusBar,
    QVBoxLayout,
    QWidget,
    QComboBox,
    QLineEdit,
    QSpinBox,
    QDialog,
)

from hush.app_icon import app_icon
from hush.corrections import MissedAdRange, frames_for_seconds, last_mute_episode
from hush.frame_pipeline import CorrectionRecord, FramePipeline, FrameResult, load_model
from hush.label_store import LabelStore, read_setting
from hush.live_display import LiveDisplay
from hush.monitor_bar import (
    CANCEL_OVERRIDE_BUTTON_TEXT, MISSED_AD_BUTTON_TEXT, RETRAIN_BUTTON_TEXT,
    WRONG_MUTE_BUTTON_TEXT, ButtonSpec, Flow, MonitorState, bar_spec, can_start_missed_ad,
    header_status, plural,
)
from hush.mute_fsm import HoldStats, MuteMode
from hush.selection import SelectionManager
from hush.remote_server import (
    CMD_MISSED_AD_CANCEL, CMD_MISSED_AD_END, CMD_MISSED_AD_MARK, CMD_MISSED_AD_NUDGE,
    CMD_MISSED_AD_START, CMD_PAUSE, CMD_RELABEL, CMD_RETRAIN, CMD_UNDO, CMD_WRONG_MUTE,
    TRAINING_DONE, TRAINING_FAILED, TRAINING_IDLE, TRAINING_RUNNING,
    RemoteServer, RemoteSnapshot, RemoteTraining, remote_port_to_use, remote_url,
)
from hush.sandbox import (
    SandboxBar, SandboxControls, SandboxPathError, SandboxPaths, SyntheticSource,
    check_sandbox_paths,
)
from hush.server import HushServer, FrameData
from hush.model_browser import ModelBrowser
from hush.train import DEFAULT_MODELS_DIR, default_model_path, score_labeled_frames
from hush.train_worker import TrainWorker
from hush.settings_dialog import (
    KEY_ACTIVE_MODEL, KEY_BULK_INTERVAL, KEY_LIVE_INTERVAL,
    KEY_MUTE_DELAY, KEY_REMOTE_ENABLED, KEY_REMOTE_PORT, KEY_SCREENSHOT_DIR,
    KEY_UNMUTE_DELAY, DEFAULT_REMOTE_PORT, SettingsDialog, setting_is_true,
)

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

LABEL_COLORS = {
    "ad": "#c0392b",
    "content": "#27ae60",
    "neither": "#7f8c8d",
    "ignore": "#8e44ad",
    None: "#bdc3c7",
}
UNCERTAIN_COLOR = "#e67e22"

# Selection is shown the macOS way, in a blue that no prediction uses, around
# the tile rather than instead of its prediction color.
SELECTION_COLOR = "#0a84ff"
SELECTION_TINT = "#cce4ff"
SELECTION_RING = 3          # px of blue ring
SELECTION_GAP = 2           # px of tint between the ring and the tile
SELECTION_SPACE = SELECTION_RING + SELECTION_GAP
SELECTION_BADGE_SIZE = 22
SELECTION_BADGE_INSET = 4

THUMB_SIZE = 140
STRIP_THUMB_W = THUMB_SIZE // 2          # half width: a quarter of a frame's area
STRIP_THUMB_H = STRIP_THUMB_W * 9 // 16
STRIP_BORDER = 2
STRIP_SPACING = 4
STRIP_CELL_W = STRIP_THUMB_W + 2 * STRIP_BORDER + STRIP_SPACING
STRIP_LABEL_W = 270
STRIP_MARGIN = 12
STRIP_HEIGHT = STRIP_THUMB_H + 2 * STRIP_BORDER + 8
TILE_W = THUMB_SIZE + 10    # a tile: image, caption and prediction border
TILE_H = THUMB_SIZE + 28
GRID_PADDING = 4
CELL_W = TILE_W + 2 * SELECTION_SPACE + GRID_PADDING
CELL_H = TILE_H + 2 * SELECTION_SPACE + GRID_PADDING
GRID_MARGIN = 8
HISTORY_SIZE = 150        # frames kept (5 min at 2 s); the phone shows all of them
LIVE_DISPLAY_SIZE = 40    # newest frames shown in the desktop grid
REMOTE_STATUS_NOT_MONITORING = "NOT MONITORING"
RETRAIN_NOTES = "Retrained from Hush's Retrain button"
# After a Wrong mute, stay unmuted until this much content in a row. Wrong
# mutes now come almost only from athlete bios, where the prediction flaps,
# and a bio usually cuts back to the game, not to an ad. So holding too long
# rarely costs anything (Missed ad covers it), while too short means
# another wrong mute.
WRONG_MUTE_HOLD_S = 30
# Wrong mute stays available this long after Hush unmutes on its own.
WRONG_MUTE_GRACE_S = 5
MISSED_AD_CONTEXT_FRAMES = 4  # shown before a missed ad's start when the grid holds still
TRAIN_STAGE_TEXT = {"extracting": "extracting features", "training": "cross-validating"}
SLIDE_DURATION_MS = 300
# When a held grid is released, the frames that arrived meanwhile move in
# from the strip over about this long, in at most this many steps.
CATCH_UP_DURATION_MS = 1000
CATCH_UP_MAX_STEPS = 12
SELECT_HINT = "Click, shift-click or drag to select, \u2318-click to add or remove"
AUTOSCROLL_MARGIN = 40  # px from the grid's top or bottom where a drag scrolls it
AUTOSCROLL_STEP = 20    # px per pointer move
FADE_S = 0.25  # frames fade into the grid, and out of the strip, over this long
LEAVING_THUMB_NAME = "leaving"  # a strip tile fading out
DEFAULT_MONITOR_INTERVAL = 2.0
DEFAULT_BULK_INTERVAL = 7

STATUS_STYLES = {
    "LIVE": ("LIVE", "#2ecc71"),
    "MUTED": ("MUTED", "#e74c3c"),
    "OVERRIDE": ("OVERRIDE", "#e67e22"),
    "PAUSED": ("PAUSED", "#e67e22"),
    "DISCONNECTED": ("WAITING FOR EXTENSION", "#95a5a6"),
    "NO MODEL": ("NO MODEL", "#e67e22"),
    "CAPTURING": ("CAPTURING", "#3498db"),
    "IDLE": ("IDLE", "#95a5a6"),
}

MODE_LIVE = "live"
MODE_BULK = "bulk"

FILTER_OPTIONS = ["All", "Unlabeled", "Ad", "Content", "Neither", "Ignore"]
FILTER_TO_LABEL = {
    "All": None,
    "Unlabeled": "unlabeled",
    "Ad": "ad",
    "Content": "content",
    "Neither": "neither",
    "Ignore": "ignore",
}


# ── Signal bridge (server thread → GUI thread) ───────────────────────────────

class SignalBridge(QObject):
    """Emits Qt signals from non-GUI threads so slots run on the main thread."""
    frame_received = pyqtSignal(object)       # FrameData
    override_received = pyqtSignal(bool)      # muted
    connection_changed = pyqtSignal(bool)     # connected
    remote_command = pyqtSignal(str, dict)    # phone remote: command name, args


def _apply_button_spec(button: QPushButton, spec: ButtonSpec):
    button.setText(spec.text)
    button.setToolTip(spec.tooltip)
    button.setVisible(spec.visible)
    button.setEnabled(spec.enabled)


def _signed(n: Optional[int]) -> str:
    return "?" if n is None else f"{n:+d}"


def _mute_frame_id(episode: list[FrameResult]) -> str:
    """Identifies a mute episode by the frame where Hush muted."""
    return next(r.frame_id for r in episode if r.fsm_action == "mute")


# ── Thumbnail widget ──────────────────────────────────────────────────────────

def _thumbnail(path: str, width: int, height: int) -> QPixmap:
    """The image at `path` scaled to fit, cached: the grid redraws often.

    The key includes the file's modification time, so a changed file is
    reloaded. A missing file gives a null pixmap.
    """
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return QPixmap()
    key = f"thumb:{width}x{height}:{mtime}:{path}"
    pixmap = QPixmapCache.find(key)
    if pixmap is None:
        pixmap = QPixmap(path)
        if not pixmap.isNull():
            pixmap = pixmap.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            QPixmapCache.insert(key, pixmap)
    return pixmap


def _fade(widget: QWidget, start: float, end: float, seconds: float, on_done=None):
    """Animate the widget's opacity from `start` to `end`."""
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(start)
    widget.setGraphicsEffect(effect)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(max(1, round(seconds * 1000)))
    animation.setStartValue(start)
    animation.setEndValue(end)
    if on_done is not None:
        animation.finished.connect(on_done)
    animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


def _prediction_color(result: FrameResult) -> str:
    """The color that shows what the model (or the user) says a frame is."""
    if result.uncertain and not result.relabeled:
        return UNCERTAIN_COLOR
    return LABEL_COLORS.get(result.display_label, LABEL_COLORS[None])


class FrameThumb(QFrame):
    """A single thumbnail in the grid. Works for both Live and Bulk modes.

    For Live mode, displays classifier prediction and confidence.
    For Bulk mode, displays the user-assigned label (or 'unlabeled').

    The tile's border and caption always show the prediction (or label).
    Selection is drawn separately: a blue ring and tint around the tile and a
    check badge on the image.
    """

    pressed = pyqtSignal(int, bool, bool)  # index, shift held, ⌘ held
    dragged = pyqtSignal(QPoint)           # the pointer's global position
    released = pyqtSignal()

    def __init__(self, result: FrameResult, idx: int,
                 selected: bool = False, parent=None):
        super().__init__(parent)
        self.result = result
        self.idx = idx
        self.selected = False
        self._badge: Optional[QLabel] = None
        self.setFixedSize(TILE_W + 2 * SELECTION_SPACE, TILE_H + 2 * SELECTION_SPACE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SELECTION_GAP, SELECTION_GAP, SELECTION_GAP, SELECTION_GAP)
        outer.addWidget(self._build_tile(result))
        self._style_selection()
        self.set_selected(selected)

    def set_selected(self, selected: bool):
        """Show or hide the selection ring and badge, without rebuilding the tile."""
        if selected == self.selected:
            return
        self.selected = selected
        self._style_selection()
        if selected:
            self._badge = self._add_badge(self._img_label, self._pixmap)
            self._badge.show()
        elif self._badge is not None:
            self._badge.setParent(None)
            self._badge.deleteLater()
            self._badge = None

    def _style_selection(self):
        ring, tint = (SELECTION_COLOR, SELECTION_TINT) if self.selected else ("transparent",) * 2
        self.setStyleSheet(
            f"FrameThumb {{ border: {SELECTION_RING}px solid {ring}; "
            f"border-radius: 8px; background: {tint}; }}"
        )

    def _build_tile(self, result: FrameResult) -> QFrame:
        display_label = result.display_label
        border_color = _prediction_color(result)

        tile = QFrame()
        tile.setObjectName("tile")
        tile.setFixedSize(TILE_W, TILE_H)
        tile.setStyleSheet(
            f"QFrame#tile {{ border: 2px solid {border_color}; "
            f"border-radius: 4px; background: #d5d8dc; }}"
        )
        layout = QVBoxLayout(tile)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(1)
        layout.addWidget(self._build_image(result))

        # Caption
        corrected = "  \u2713" if result.relabeled else ""
        if display_label and result.prob_ad is not None:
            caption = f"{display_label}  {result.prob_ad:.0%}{corrected}"
        elif display_label:
            caption = f"{display_label}{corrected}"
        else:
            caption = "unlabeled"
        cap_label = QLabel(caption)
        cap_label.setObjectName("caption")
        cap_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap_label.setFont(QFont("Helvetica", 9))
        cap_label.setStyleSheet(
            f"background: {border_color}; color: white; "
            f"border-radius: 2px; padding: 1px;"
        )
        layout.addWidget(cap_label)
        return tile

    def _build_image(self, result: FrameResult) -> QLabel:
        img_label = QLabel()
        img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img_label.setFixedSize(THUMB_SIZE, THUMB_SIZE - 10)

        pixmap = _thumbnail(result.path, THUMB_SIZE, THUMB_SIZE - 10)
        if pixmap.isNull():
            img_label.setText("[missing]")
        else:
            img_label.setPixmap(pixmap)
        self._img_label, self._pixmap = img_label, pixmap
        return img_label

    @staticmethod
    def _add_badge(img_label: QLabel, pixmap: QPixmap) -> QLabel:
        """A blue check in the image's top-right corner, as in Photos."""
        badge = QLabel("\u2713", img_label)
        badge.setObjectName("selection_badge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(SELECTION_BADGE_SIZE, SELECTION_BADGE_SIZE)
        badge.setStyleSheet(
            f"background: {SELECTION_COLOR}; color: white; font-weight: bold; "
            f"border: 2px solid white; border-radius: {SELECTION_BADGE_SIZE // 2}px;"
        )
        # The image is centered in the label, so place the badge on the image itself.
        width, height = img_label.width(), img_label.height()
        image_w = pixmap.width() if not pixmap.isNull() else width
        image_h = pixmap.height() if not pixmap.isNull() else height
        right = (width + image_w) // 2
        top = (height - image_h) // 2
        badge.move(right - SELECTION_BADGE_SIZE - SELECTION_BADGE_INSET,
                   top + SELECTION_BADGE_INSET)
        return badge

    def mousePressEvent(self, event):
        modifiers = event.modifiers()
        # On macOS, Qt reports ⌘ as the Control modifier.
        self.pressed.emit(self.idx, bool(modifiers & Qt.KeyboardModifier.ShiftModifier),
                          bool(modifiers & Qt.KeyboardModifier.ControlModifier))

    def mouseMoveEvent(self, event):
        # The pressed tile keeps getting moves while the button is down,
        # wherever the pointer goes, so it reports them for the drag.
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.dragged.emit(event.globalPosition().toPoint())

    def mouseReleaseEvent(self, event):
        self.released.emit()


class LiveStrip(QWidget):
    """While the live grid is held, the frames arriving behind it.

    A conveyor: newest on the left, the oldest dropping off the right end.
    Its row stays reserved while the grid runs, so holding the grid never
    pushes it down under the pointer.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(STRIP_HEIGHT)
        # Take the window's width, never set it: capacity() follows the width,
        # so a strip that grew with its frames would widen the window without end.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("background: #ecf0f1;")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(STRIP_MARGIN, 0, STRIP_MARGIN, 0)
        layout.setSpacing(STRIP_SPACING)
        self.count_label = QLabel()
        self.count_label.setFixedWidth(STRIP_LABEL_W)
        self.count_label.setFont(QFont("Helvetica", 12, QFont.Weight.Bold))
        self.count_label.setStyleSheet("color: #7f8c8d;")
        layout.addWidget(self.count_label)
        self._frames_layout = QHBoxLayout()
        self._frames_layout.setSpacing(STRIP_SPACING)
        layout.addLayout(self._frames_layout)
        layout.addStretch(1)
        self.thumbs: list[QLabel] = []
        self._thumb_by_frame: dict[str, QLabel] = {}
        self._shown: Optional[tuple[str, ...]] = None

    def capacity(self) -> int:
        return max(0, (self.width() - 2 * STRIP_MARGIN - STRIP_LABEL_W) // STRIP_CELL_W)

    def show_frames(self, frames: Optional[list[FrameResult]]):
        """Show `frames` (newest first), or nothing at all when None (the grid is running)."""
        shown = None if frames is None else tuple(f.frame_id for f in frames[:self.capacity()])
        if frames is None:
            self.count_label.setText("")
        elif frames:
            self.count_label.setText(f"Still capturing \u00b7 {plural(len(frames), 'new frame')}")
        else:
            self.count_label.setText("Still capturing \u00b7 no new frames yet")
        if shown == self._shown:
            return
        self._shown = shown
        # Frames that stay keep their tiles; new ones get tiles; the rest fade out.
        old, self._thumb_by_frame = self._thumb_by_frame, {}
        for thumb in old.values():
            self._frames_layout.removeWidget(thumb)
        for frame in (frames or [])[:self.capacity()]:
            thumb = old.pop(frame.frame_id, None) or self._thumb(frame)
            self._thumb_by_frame[frame.frame_id] = thumb
            self._frames_layout.addWidget(thumb)
        for thumb in old.values():
            self._fade_out(thumb)
        self.thumbs = list(self._thumb_by_frame.values())

    @staticmethod
    def _fade_out(thumb: QLabel):
        """Fade a leaving tile out where it was, behind the others, then delete it."""
        thumb.setObjectName(LEAVING_THUMB_NAME)
        thumb.lower()
        _fade(thumb, 1.0, 0.0, FADE_S, on_done=thumb.deleteLater)

    @staticmethod
    def _thumb(result: FrameResult) -> QLabel:
        thumb = QLabel()
        thumb.setFixedSize(STRIP_THUMB_W + 2 * STRIP_BORDER, STRIP_THUMB_H + 2 * STRIP_BORDER)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setStyleSheet(f"border: {STRIP_BORDER}px solid {_prediction_color(result)};")
        pixmap = _thumbnail(result.path, STRIP_THUMB_W, STRIP_THUMB_H)
        if not pixmap.isNull():
            thumb.setPixmap(pixmap)
        return thumb


class PlaceholderThumb(QFrame):
    """An empty dashed-border cell for unfilled grid positions."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(TILE_W + 2 * SELECTION_SPACE, TILE_H + 2 * SELECTION_SPACE)
        self.setStyleSheet(  # the margin lines it up with a tile, not its selection ring
            f"PlaceholderThumb {{ border: 2px dashed #bdc3c7; border-radius: 4px; "
            f"background: transparent; margin: {SELECTION_SPACE}px; }}"
        )


# ── Zoom window ──────────────────────────────────────────────────────────────

class ZoomWindow(QDialog):
    """Full-size image viewer with arrow-key navigation and relabeling.

    Labeling advances to the next frame rather than closing the window, so
    the user can work through a sequence without re-opening zoom each time.
    The ``navigated`` signal fires whenever the displayed frame changes so
    the background grid can track the selection.
    """

    relabeled = pyqtSignal(int, str)    # (index_in_items, label)
    deleted = pyqtSignal(int)           # index_in_items
    navigated = pyqtSignal(object)      # FrameResult currently displayed
    undo_requested = pyqtSignal()

    def __init__(self, items: list[FrameResult], start_idx: int, parent=None):
        super().__init__(parent)
        self._items = items
        self._idx = start_idx
        self.setWindowTitle("Zoom")
        self.resize(900, 700)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._img_label = QLabel()
        self._img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_label.setStyleSheet("background: black;")
        layout.addWidget(self._img_label, stretch=1)

        self._info_label = QLabel()
        self._info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._info_label.setFont(QFont("Helvetica", 11))
        self._info_label.setStyleSheet(
            "padding: 6px; background: #1a252f; color: #ecf0f1;"
        )
        layout.addWidget(self._info_label)

        self._show(self._idx)

    def _show(self, idx: int):
        if idx < 0 or idx >= len(self._items):
            return
        self._idx = idx
        item = self._items[idx]

        pixmap = QPixmap(item.path)
        if not pixmap.isNull():
            scaled = pixmap.scaled(
                self._img_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_label.setPixmap(scaled)
        else:
            self._img_label.setText("[cannot load image]")

        label = item.user_label or item.pred_label or "unlabeled"
        fname = os.path.basename(item.path)
        self._info_label.setText(f"{fname}  [{label}]")
        self.setWindowTitle(f"{fname}  [{label}]")
        self.navigated.emit(item)

    def keyPressEvent(self, event):
        key = event.text().lower()
        label_map = {"a": "ad", "c": "content", "n": "neither", "x": "ignore"}

        if key in label_map:
            self.relabeled.emit(self._idx, label_map[key])
            self._items.pop(self._idx)
            if not self._items:
                self.close()
            elif self._idx < len(self._items):
                self._show(self._idx)   # next item slid into this position
            else:
                self._show(self._idx - 1)
        elif key == "d":
            self.deleted.emit(self._idx)
            # Advance or close
            if self._idx < len(self._items) - 1:
                self._show(self._idx)  # items list was modified externally
            elif self._idx > 0:
                self._show(self._idx - 1)
            else:
                self.close()
        elif event.key() == Qt.Key.Key_Left:
            self._show(self._idx - 1)
        elif event.key() == Qt.Key.Key_Right:
            self._show(self._idx + 1)
        elif event.key() == Qt.Key.Key_Escape:
            self.close()
        elif (event.key() == Qt.Key.Key_Z and
              event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.undo_requested.emit()
        else:
            super().keyPressEvent(event)


# ── Main Window ───────────────────────────────────────────────────────────────

class HushApp(QMainWindow):
    def __init__(self, args):
        super().__init__()
        self.args = args
        if args.sandbox_dir:
            self.setWindowTitle(f"Hush \u2014 SANDBOX \u2014 {args.sandbox_dir}")
        else:
            self.setWindowTitle("Hush")
        self.resize(960, 540)

        self._store = LabelStore(args.db)
        self._mode = MODE_LIVE

        # Selection manager (shared between modes)
        self._sel = SelectionManager(on_change=self._on_selection_changed)

        # ── Live mode state ──────────────────────────────────────────────
        self._history: deque[FrameResult] = deque(maxlen=args.history_size)
        self._live_frame_count: int = 0  # never capped; drives placeholder phase
        self._live_display = LiveDisplay(LIVE_DISPLAY_SIZE)
        self._catch_up_timer = QTimer(self)
        self._catch_up_timer.timeout.connect(self._catch_up_step)
        self._catch_up_frames_per_step = 1
        # Fading frames into the grid. The grid is rebuilt on every redraw, so
        # each fade's start time is kept to resume it on the new tile.
        self._fade_started: dict[str, float] = {}
        self._grid_shown_ids: Optional[set[str]] = None  # None: next draw fades nothing
        # While the mouse is down on a tile, rebuilding the grid would delete
        # the tile that's receiving the drag, so rebuilds wait for the release.
        self._pointer_down = False
        self._render_pending = False
        self._pipeline: Optional[FramePipeline] = None
        self._model_name: str = ""
        self._pending_user_unmuted = False
        self._pending_user_muted = False

        # ── Phone remote state ───────────────────────────────────────────
        self._remote: Optional[RemoteServer] = None
        self._last_correction: Optional[CorrectionRecord] = None  # undo target
        self._corrected_mute_id: Optional[str] = None  # last episode Wrong mute fixed
        self._missed_ad: Optional[MissedAdRange] = None
        self._missed_ad_muted = False  # did the open missed-ad range mute the tab?
        self._scroll_to_missed_ad_start = False  # once, when the grid holds a finished ad
        self._train_worker: Optional[TrainWorker] = None
        self._training = RemoteTraining()
        self._model_summary = ""  # active model's name and AUC, set on load

        # ── Bulk mode state ──────────────────────────────────────────────
        self._bulk_all_rows: list[dict] = []
        self._bulk_filtered_rows: list[dict] = []
        self._bulk_page: int = 0
        self._bulk_capturing: bool = False
        self._bulk_session_count: int = 0
        self._bulk_capture_items: list[FrameResult] = []  # session-local list for stable grid
        self._undo_stack: list[tuple[list[str], dict[str, Optional[str]]]] = []

        # ── Score sort state ─────────────────────────────────────────────
        self._model_path: str = ""
        # {screenshot_id: (p_true_label, p_ad)} — populated on demand, cleared on model change
        self._score_cache: dict[int, tuple[float, float]] = {}
        self._bulk_n_scored: int = 0
        self._bulk_n_unscored: int = 0

        # ── Grid rendering state ─────────────────────────────────────────
        self._grid_children: list[QWidget] = []
        self._animations: list[QPropertyAnimation] = []
        self._prev_n_placeholders: int = -1  # sentinel for first render

        # Signal bridge for thread-safe GUI updates
        self._bridge = SignalBridge()
        self._bridge.frame_received.connect(self._on_frame_received)
        self._bridge.override_received.connect(self._on_override)
        self._bridge.connection_changed.connect(self._on_connection_changed)
        self._bridge.remote_command.connect(self._on_remote_command)

        # Frame source: the extension server, or synthetic frames in the sandbox
        self._sandbox_controls: Optional[SandboxControls] = None
        if args.sandbox_dir:
            self._sandbox_controls = SandboxControls()
            self._server = SyntheticSource(
                self._sandbox_controls,
                on_frame=lambda fd: self._bridge.frame_received.emit(fd),
                on_connection_change=lambda c: self._bridge.connection_changed.emit(c),
            )
        else:
            self._server = HushServer(
                port=args.port,
                on_frame=lambda fd: self._bridge.frame_received.emit(fd),
                on_override=lambda m: self._bridge.override_received.emit(m),
                on_connection_change=lambda c: self._bridge.connection_changed.emit(c),
            )

        # Override CLI arg defaults with any persisted settings
        self._load_persisted_settings()

        self._build_ui()

        # Use persisted model selection if available, fall back to CLI arg
        saved_model = self._store.get_setting(KEY_ACTIVE_MODEL, '')
        model_path = saved_model if saved_model and os.path.isfile(saved_model) else args.model
        self._load_model(model_path)

        # If no model is available, open into Bulk Capture mode so the user
        # can start collecting training data immediately.
        if not self._pipeline:
            self._mode = MODE_BULK
            self._update_mode_buttons()
            self._bulk_controls.setVisible(True)

        self._server.start()
        self._sync_remote()
        self._update_status()

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self._sandbox_bar: Optional[SandboxBar] = None
        if self._sandbox_controls:
            self._sandbox_bar = SandboxBar(self._sandbox_controls, self.args.sandbox_dir)
            main_layout.addWidget(self._sandbox_bar)

        # Header bar
        header = QWidget()
        header.setStyleSheet("background: #1a252f;")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 8, 16, 8)

        self._status_label = QLabel("WAITING FOR EXTENSION")
        self._status_label.setFont(QFont("Helvetica", 20, QFont.Weight.Bold))
        self._status_label.setStyleSheet("color: #95a5a6;")
        header_layout.addWidget(self._status_label)

        self._info_label = QLabel("")
        self._info_label.setFont(QFont("Helvetica", 11))
        self._info_label.setStyleSheet("color: #95a5a6;")
        header_layout.addWidget(self._info_label, stretch=1)

        # Mode button bar — both always visible, active one highlighted
        mode_bar = QWidget()
        mode_bar.setStyleSheet("background: transparent;")
        mode_bar_layout = QHBoxLayout(mode_bar)
        mode_bar_layout.setContentsMargins(0, 0, 0, 0)
        mode_bar_layout.setSpacing(0)

        self._live_btn = QPushButton("Live Monitoring")
        self._live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._live_btn.clicked.connect(self._switch_to_live)
        mode_bar_layout.addWidget(self._live_btn)

        self._bulk_btn = QPushButton("Training Data")
        self._bulk_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bulk_btn.clicked.connect(self._switch_to_bulk)
        mode_bar_layout.addWidget(self._bulk_btn)

        header_layout.addWidget(mode_bar)
        self._update_mode_buttons()

        # Models button
        self._models_btn = QPushButton("Models")
        self._models_btn.setStyleSheet(
            "QPushButton { background: #2c3e50; color: white; "
            "border: none; border-radius: 6px; padding: 6px 14px; }"
            "QPushButton:hover { background: #34495e; }"
        )
        self._models_btn.clicked.connect(self._open_model_browser)
        header_layout.addWidget(self._models_btn)

        # Settings gear button
        self._settings_btn = QPushButton("Settings")
        self._settings_btn.setToolTip("Settings")
        self._settings_btn.setStyleSheet(
            "QPushButton { background: #2c3e50; color: white; "
            "border: none; border-radius: 6px; padding: 6px 14px; }"
            "QPushButton:hover { background: #34495e; }"
        )
        self._settings_btn.clicked.connect(self._open_settings)
        header_layout.addWidget(self._settings_btn)

        # macOS Preferences menu entry (Cmd+,) — Qt auto-moves it to the app menu
        prefs_action = QAction("Preferences...", self)
        prefs_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        prefs_action.triggered.connect(self._open_settings)
        self.menuBar().addMenu("Hush").addAction(prefs_action)

        # Pause / Start-Stop button
        self._action_btn = QPushButton("\u23f8  Pause")
        self._action_btn.setFont(QFont("Helvetica", 14))
        self._action_btn.setStyleSheet(
            "QPushButton { background: #2c3e50; color: white; "
            "border: none; border-radius: 6px; padding: 6px 14px; }"
            "QPushButton:hover { background: #34495e; }"
        )
        self._action_btn.clicked.connect(self._on_action_btn)
        header_layout.addWidget(self._action_btn)

        main_layout.addWidget(header)

        # ── Bulk controls bar (hidden in Live mode) ──────────────────────
        self._bulk_controls = QWidget()
        self._bulk_controls.setStyleSheet("background: #d5d8dc;")
        bc_layout = QHBoxLayout(self._bulk_controls)
        bc_layout.setContentsMargins(12, 6, 12, 6)

        bc_layout.addWidget(QLabel("Filter:"))
        self._filter_combo = QComboBox()
        self._filter_combo.addItems(FILTER_OPTIONS)
        self._filter_combo.setFixedWidth(130)
        self._filter_combo.setMinimumHeight(30)
        self._filter_combo.currentTextChanged.connect(self._apply_bulk_filter)
        bc_layout.addWidget(self._filter_combo)

        bc_layout.addWidget(QLabel("Search:"))
        self._search_input = QLineEdit()
        self._search_input.setFixedWidth(180)
        self._search_input.returnPressed.connect(self._apply_bulk_filter)
        bc_layout.addWidget(self._search_input)

        search_btn = QPushButton("Go")
        search_btn.setFixedWidth(40)
        search_btn.clicked.connect(self._apply_bulk_filter)
        bc_layout.addWidget(search_btn)

        clear_btn = QPushButton("\u2715")
        clear_btn.setFixedWidth(28)
        clear_btn.clicked.connect(self._clear_search)
        bc_layout.addWidget(clear_btn)

        bc_layout.addWidget(QLabel("Sort:"))
        self._sort_combo = QComboBox()
        self._sort_combo.addItems(["Newest first", "Suspicious first"])
        self._sort_combo.setFixedWidth(150)
        self._sort_combo.setMinimumHeight(30)
        self._sort_combo.setEnabled(False)
        self._sort_combo.setToolTip("Load a trained model to enable score sort")
        self._sort_combo.currentTextChanged.connect(self._apply_bulk_filter)
        bc_layout.addWidget(self._sort_combo)

        bc_layout.addStretch()

        bc_layout.addWidget(QLabel("Interval:"))
        self._interval_spin = QSpinBox()
        self._interval_spin.setRange(1, 60)
        self._interval_spin.setValue(self.args.bulk_interval)
        self._interval_spin.setSuffix("s")
        self._interval_spin.setFixedWidth(80)
        self._interval_spin.setMinimumHeight(30)
        self._interval_spin.valueChanged.connect(self._on_interval_changed)
        bc_layout.addWidget(self._interval_spin)

        bc_layout.addStretch()

        self._btn_prev = QPushButton("\u2039 Prev")
        self._btn_prev.clicked.connect(self._prev_page)
        bc_layout.addWidget(self._btn_prev)

        self._page_label = QLabel("Page 1/1")
        self._page_label.setFont(QFont("Helvetica", 10))
        bc_layout.addWidget(self._page_label)

        self._btn_next = QPushButton("Next \u203a")
        self._btn_next.clicked.connect(self._next_page)
        bc_layout.addWidget(self._btn_next)

        self._bulk_controls.setVisible(False)
        main_layout.addWidget(self._bulk_controls)

        # ── Live controls bar (Monitor mode only) ────────────────────────
        self._live_controls = QWidget()
        self._live_controls.setStyleSheet("background: #d5d8dc;")
        lc_layout = QHBoxLayout(self._live_controls)
        lc_layout.setContentsMargins(12, 6, 12, 6)
        # Left: the corrections, changing with each step of a missed ad.
        # Wrong mute is second so that hiding it moves nothing you'd click next.
        # Texts, tooltips and visibility come from bar_spec on every update.
        self._missed_ad_btn = self._control_button(
            MISSED_AD_BUTTON_TEXT, "#c0392b", self._on_flow_button)
        lc_layout.addWidget(self._missed_ad_btn)
        self._wrong_mute_btn = self._control_button(
            WRONG_MUTE_BUTTON_TEXT, "#27ae60", lambda: self._run_correction(self._fix_wrong_mute))
        lc_layout.addWidget(self._wrong_mute_btn)
        self._cancel_override_btn = self._control_button(
            CANCEL_OVERRIDE_BUTTON_TEXT, "#2980b9", lambda: self._run_correction(self._cancel_override))
        lc_layout.addWidget(self._cancel_override_btn)
        self._escape_btn = self._control_button("", "#34495e", self._on_escape)
        lc_layout.addWidget(self._escape_btn)
        lc_layout.addSpacing(12)
        self._paused_label = QLabel()
        self._paused_label.setFont(QFont("Helvetica", 13, QFont.Weight.Bold))
        self._paused_label.setStyleSheet("color: #c0392b;")
        lc_layout.addWidget(self._paused_label)
        lc_layout.addStretch(1)
        # Right: Retrain acts on all the corrections, not one mistake.
        self._retrain_btn = self._control_button(
            RETRAIN_BUTTON_TEXT, "#2980b9", lambda: self._run_correction(self._retrain))
        lc_layout.addWidget(self._retrain_btn)
        self._live_controls.setVisible(False)
        main_layout.addWidget(self._live_controls)
        self._live_strip = LiveStrip()
        self._live_strip.setVisible(False)
        main_layout.addWidget(self._live_strip)

        # ── Thumbnail grid ───────────────────────────────────────────────
        self._scroll_area = QScrollArea()
        self._scroll_area.setStyleSheet(
            "QScrollArea { background: #ecf0f1; border: none; }"
        )
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._grid_surface = QWidget()
        self._grid_surface.setStyleSheet("background: #ecf0f1;")
        self._scroll_area.setWidget(self._grid_surface)
        main_layout.addWidget(self._scroll_area, stretch=1)

        # ── Legend bar ───────────────────────────────────────────────────
        legend = QWidget()
        legend.setStyleSheet("background: #ecf0f1;")
        legend_layout = QHBoxLayout(legend)
        legend_layout.setContentsMargins(12, 4, 12, 4)
        self._legend_label = QLabel()
        self._legend_label.setFont(QFont("Helvetica", 10))
        self._legend_label.setStyleSheet("color: #7f8c8d;")
        legend_layout.addWidget(self._legend_label)
        main_layout.addWidget(legend)
        self._update_legend()

        # Status bar
        self._statusbar = QStatusBar()
        self.setStatusBar(self._statusbar)

        # Keyboard shortcuts
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self._undo)

    @staticmethod
    def _control_button(text: str, color: str, on_click) -> QPushButton:
        button = QPushButton(text)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keys stay with the grid
        button.setStyleSheet(
            f"QPushButton {{ background: {color}; color: white; border: none; "
            f"border-radius: 6px; padding: 6px 14px; font-weight: bold; }}"
            f"QPushButton:disabled {{ background: #95a5a6; }}"
        )
        button.clicked.connect(on_click)
        return button

    # ── Legend ─────────────────────────────────────────────────────────────────

    def _update_legend(self):
        if self._mode == MODE_LIVE:
            self._legend_label.setText(
                f"{SELECT_HINT}  \u00b7  "
                "A = ad   C = content   N = neither   X = ignore  \u00b7  "
                "Z = zoom   Cmd+A = select all   Esc = deselect"
            )
        else:
            self._legend_label.setText(
                f"{SELECT_HINT}  \u00b7  "
                "A = ad   C = content   N = neither   X = ignore   D = delete  \u00b7  "
                "Z = zoom   Cmd+A = select all   Esc = deselect  \u00b7  "
                "\u2190/\u2192 = page   Ctrl+Z = undo"
            )

    def _update_mode_buttons(self):
        active_style = (
            "QPushButton { background: #2980b9; color: white; "
            "border: none; border-radius: 6px 0 0 6px; padding: 6px 14px; }"
            "QPushButton:hover { background: #3498db; }"
        )
        inactive_style = (
            "QPushButton { background: #2c3e50; color: #95a5a6; "
            "border: none; border-radius: 0 6px 6px 0; padding: 6px 14px; }"
            "QPushButton:hover { background: #34495e; color: white; }"
        )
        # Swap border-radius depending on which is active
        if self._mode == MODE_LIVE:
            self._live_btn.setStyleSheet(active_style)
            self._bulk_btn.setStyleSheet(inactive_style)
        else:
            self._live_btn.setStyleSheet(
                inactive_style.replace("0 6px 6px 0", "6px 0 0 6px")
            )
            self._bulk_btn.setStyleSheet(
                active_style.replace("6px 0 0 6px", "0 6px 6px 0")
            )

    # ── Key bindings ──────────────────────────────────────────────────────────

    def keyPressEvent(self, event):
        # Don't handle keys when a child widget (search box, spinbox) has focus
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QSpinBox)):
            super().keyPressEvent(event)
            return

        key = event.text().lower()
        label_map = {"a": "ad", "c": "content", "n": "neither", "x": "ignore"}

        if key in label_map and self._mode == MODE_LIVE and self._missed_ad is not None:
            self._on_label_key_while_bracketing(label_map[key])
        elif key in label_map and self._sel.count() > 0:
            self._relabel_selected(label_map[key])
        elif key == "w" and self._mode == MODE_LIVE:
            self._run_correction(self._fix_wrong_mute)
        elif key == "m" and self._mode == MODE_LIVE:
            self._on_missed_ad_key()
        elif key == "d" and self._mode == MODE_BULK and self._sel.count() > 0:
            self._delete_selected()
        elif key == "z":
            self._open_zoom_for_last_clicked()
        elif event.key() == Qt.Key.Key_Escape:
            self._on_escape()
        elif event.key() == Qt.Key.Key_Left and self._mode == MODE_BULK:
            self._prev_page()
        elif event.key() == Qt.Key.Key_Right and self._mode == MODE_BULK:
            self._next_page()
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier
              and event.key() == Qt.Key.Key_A):
            self._select_all_visible()
        else:
            super().keyPressEvent(event)

    def _on_escape(self):
        """Esc or the Cancel / Resume button: drop a missed ad, clear the selection."""
        if self._mode == MODE_LIVE and self._missed_ad is not None:
            self._run_correction(self._cancel_missed_ad)
        self._sel.clear()
        self._render_grid()

    def _on_label_key_while_bracketing(self, label: str):
        """A marks the missed ad; any other label relabels the selection, then
        abandons the range."""
        if label == "ad":
            self._run_correction(self._mark_missed_ad)
        else:
            self._relabel_selected(label)
            self._run_correction(self._cancel_missed_ad)

    def _select_all_visible(self):
        keys = self._visible_keys()
        self._sel.select_all(keys)
        self._render_grid()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._mode == MODE_BULK and not self._bulk_capturing:
            self._render_grid()

    # ── Mode switching ────────────────────────────────────────────────────────

    def _switch_to_bulk(self):
        if self._mode == MODE_BULK:
            return
        # Stop bulk capture if somehow running (shouldn't be, but defensive)
        self._bulk_capturing = False
        self._bulk_capture_items.clear()

        # Tear down live state
        self._teardown_live()

        self._mode = MODE_BULK
        self._sel.clear()
        self._update_mode_buttons()
        self._bulk_controls.setVisible(True)
        self._update_legend()

        # Tell extension to idle (bulk starts in stopped state)
        if self._server.extension.connected:
            self._server.set_mode("idle")

        self._reload_bulk_data()
        self._render_grid()
        QTimer.singleShot(0, self._render_grid)
        self._update_status()

    def _switch_to_live(self):
        if self._mode == MODE_LIVE:
            return
        # Stop bulk capture if running
        if self._bulk_capturing:
            self._bulk_capturing = False

        self._mode = MODE_LIVE
        self._sel.clear()
        self._prev_n_placeholders = -1
        self._grid_shown_ids = None
        self._live_frame_count = len(self._history)  # sync phase with existing history
        self._update_mode_buttons()
        self._bulk_controls.setVisible(False)
        self._update_legend()

        # Fresh FSM + pipeline
        self._teardown_live()
        saved_model = self._store.get_setting('active_model_path', '')
        model_path = saved_model if saved_model and os.path.isfile(saved_model) else self.args.model
        self._load_model(model_path)

        # Tell extension to start monitoring
        if self._server.extension.connected and self._pipeline:
            self._server.set_mode("active", interval_sec=self.args.interval)

        self._render_grid()
        # Deferred re-render: the scroll area may not have its final size yet
        # after the bulk controls bar is hidden, so re-render once layout settles.
        QTimer.singleShot(0, self._render_grid)
        self._update_status()

    def _teardown_live(self):
        """Clean up live monitor state (FSM, history, temp files)."""
        if self._pipeline:
            if self._pipeline.fsm.muted or self._missed_ad_muted:
                # The FSM is being discarded; don't leave the tab muted with
                # nothing tracking it.
                logger.info("Unmuting before discarding muted monitor state")
                self._server.unmute()
            for result in self._history:
                self._pipeline.delete_temp_file(result)
            self._pipeline.cleanup()
            self._pipeline = None
        self._history.clear()
        self._sel.clear()
        self._catch_up_timer.stop()
        self._live_display.finish_catching_up()
        self._grid_shown_ids = None
        self._pending_user_unmuted = False
        self._pending_user_muted = False
        self._last_correction = None
        self._corrected_mute_id = None
        self._missed_ad = None
        self._missed_ad_muted = False

    # ── Model loading ─────────────────────────────────────────────────────────

    def _load_model(self, model_path: str):
        if not os.path.isfile(model_path):
            logger.warning("Model not found: %s", model_path)
            self._statusbar.showMessage(f"Model not found: {model_path}")
            return

        try:
            bundle = load_model(model_path)
            self._install_model(bundle, model_path)
            self._model_name = os.path.basename(model_path)
            self._model_path = model_path
            self._model_summary = self._describe_model()
            self._training = RemoteTraining(text=self._model_summary)
            self._score_cache = {}
            self._sort_combo.setEnabled(True)
            self._sort_combo.setToolTip("")
            self._statusbar.showMessage(f"Model: {self._model_name}")
            if self._mode == MODE_BULK and not self._bulk_capturing:
                self._apply_bulk_filter(clear_selection=False)
        except Exception as e:
            logger.error("Failed to load model: %s", e)
            self._statusbar.showMessage(f"Model error: {e}")

    def _install_model(self, bundle: dict, model_path: str):
        """Put a model into service.

        If the running pipeline uses the same feature extractor, only the
        classifier is swapped: the FSM (mute state, override), frame history
        and temp frames carry over, and the extractor isn't reloaded. That is
        what makes swapping models mid-stream safe. Otherwise the live state
        is torn down and a fresh pipeline is built.
        """
        if self._pipeline and self._pipeline.can_swap(bundle):
            self._pipeline.swap_classifier(bundle)
            logger.info("Swapped classifier in place: %s", model_path)
            return

        self._teardown_live()
        self._pipeline = FramePipeline(
            bundle=bundle,
            store=self._store,
            screenshot_dir=self.args.screenshot_dir,
            mute_delay=self.args.mute_delay,
            unmute_delay=self.args.unmute_delay,
            prediction_override=self._sandbox_prediction if self._sandbox_controls else None,
        )
        logger.info("Loaded model with a new pipeline: %s", model_path)

    def _sandbox_prediction(self) -> str:
        return self._sandbox_controls.predicted

    def _open_model_browser(self):
        active = self._store.get_setting(KEY_ACTIVE_MODEL, '')
        browser = ModelBrowser(self.args.db, self.args.models_dir, active_model_path=active,
                               parent=self)
        browser.model_selected.connect(self._load_model)
        browser.exec()

    # ── Settings ──────────────────────────────────────────────────────────────

    def _load_persisted_settings(self):
        """Override CLI arg defaults with any values persisted in the settings table."""
        get = self._store.get_setting
        if v := get(KEY_LIVE_INTERVAL, ''):
            self.args.interval = float(v)
        if v := get(KEY_BULK_INTERVAL, ''):
            self.args.bulk_interval = int(v)
        if v := get(KEY_MUTE_DELAY, ''):
            self.args.mute_delay = int(v)
        if v := get(KEY_UNMUTE_DELAY, ''):
            self.args.unmute_delay = int(v)
        if v := get(KEY_SCREENSHOT_DIR, ''):
            self.args.screenshot_dir = v

    def _open_settings(self):
        current = {
            KEY_ACTIVE_MODEL:  self._store.get_setting(KEY_ACTIVE_MODEL, ''),
            KEY_LIVE_INTERVAL: self.args.interval,
            KEY_BULK_INTERVAL: self.args.bulk_interval,
            KEY_MUTE_DELAY:    self.args.mute_delay,
            KEY_UNMUTE_DELAY:  self.args.unmute_delay,
            KEY_SCREENSHOT_DIR: self.args.screenshot_dir,
            KEY_REMOTE_ENABLED: self._store.get_setting(KEY_REMOTE_ENABLED, ''),
            KEY_REMOTE_PORT: self._store.get_setting(KEY_REMOTE_PORT, '') or DEFAULT_REMOTE_PORT,
        }
        dialog = SettingsDialog(self.args.db, current, self.args.models_dir, parent=self)
        dialog.settings_changed.connect(self._apply_settings)
        dialog.exec()

    def _apply_settings(self, settings: dict):
        """Apply a settings dict to running state."""
        new_model = settings.get(KEY_ACTIVE_MODEL, '')
        if new_model and new_model != self._store.get_setting(KEY_ACTIVE_MODEL, ''):
            self._load_model(new_model)

        self.args.interval = float(settings.get(KEY_LIVE_INTERVAL, self.args.interval))
        if (self._mode == MODE_LIVE and self._pipeline
                and not self._pipeline.fsm.paused):
            self._server.set_mode("active", interval_sec=self.args.interval)

        self.args.bulk_interval = int(settings.get(KEY_BULK_INTERVAL, self.args.bulk_interval))
        self._interval_spin.setValue(self.args.bulk_interval)

        self.args.mute_delay = int(settings.get(KEY_MUTE_DELAY, self.args.mute_delay))
        self.args.unmute_delay = int(settings.get(KEY_UNMUTE_DELAY, self.args.unmute_delay))
        if self._pipeline:
            self._pipeline.fsm.mute_delay = self.args.mute_delay
            self._pipeline.fsm.unmute_delay = self.args.unmute_delay

        self._set_screenshot_dir(settings.get(KEY_SCREENSHOT_DIR, self.args.screenshot_dir))

        self._sync_remote()
        self._update_status()

    def _set_screenshot_dir(self, path: str):
        """Use a new screenshot folder, unless it would let the sandbox escape."""
        if self.args.sandbox_dir:
            try:
                check_sandbox_paths(self.args.sandbox_dir, [path])
            except SandboxPathError as e:
                logger.warning("Sandbox: ignoring the screenshot folder setting: %s", e)
                return
        self.args.screenshot_dir = path

    # ── Action button (Pause/Resume in Live, Start/Stop in Bulk) ─────────────

    def _on_action_btn(self):
        if self._mode == MODE_LIVE:
            self._toggle_pause_live()
        else:
            self._toggle_capture_bulk()

    def _toggle_pause_live(self):
        if not self._pipeline:
            return
        if self._pipeline.fsm.paused:
            self._pipeline.fsm.resume()
            self._server.set_mode("active", interval_sec=self.args.interval)
        else:
            self._pipeline.fsm.pause()
            self._server.set_mode("idle")
        self._update_status()

    def _toggle_capture_bulk(self):
        if self._bulk_capturing:
            self._bulk_capturing = False
            self._server.set_mode("idle")
            # Transition to browse grid backed by full DB
            self._reload_bulk_data()
        else:
            if not self._server.extension.connected:
                logger.warning("Cannot start capture: extension not connected")
                return
            self._bulk_capturing = True
            self._bulk_capture_items.clear()
            self._prev_n_placeholders = -1
            interval = self._interval_spin.value()
            self._server.set_mode("active", interval_sec=float(interval))
        self._render_grid()
        self._update_status()

    def _on_interval_changed(self, value: int):
        """Update capture interval while capturing."""
        if self._mode == MODE_BULK and self._bulk_capturing:
            self._server.set_mode("active", interval_sec=float(value))

    # ── Server callbacks (run on main thread via signals) ─────────────────────

    def _on_frame_received(self, frame_data: FrameData):
        if self._mode == MODE_LIVE:
            self._on_frame_live(frame_data)
        else:
            self._on_frame_bulk(frame_data)

    def _on_frame_live(self, frame_data: FrameData):
        if not self._pipeline:
            logger.warning("Frame received but no model loaded — dropping")
            return
        if self._pipeline.fsm.paused:
            return

        hold = self._pipeline.fsm.hold
        result = self._pipeline.process_frame(
            image_bytes=frame_data.image_bytes,
            timestamp=frame_data.timestamp,
            user_unmuted=self._pending_user_unmuted,
            user_muted=self._pending_user_muted,
        )
        self._pending_user_unmuted = False
        self._pending_user_muted = False
        if hold is not None and self._pipeline.fsm.hold is not hold:
            self._log_hold_end(hold)

        # Evict oldest frame if needed
        if len(self._history) == self._history.maxlen:
            old = self._history[0]
            if self._live_display.must_thaw_before_evicting(old):
                logger.info("Display paused too long: a shown frame is aging out; "
                            "clearing the selection and resuming")
                self._sel.clear()  # thaws the display
            self._sel.deselect(old.frame_id)
            self._pipeline.delete_temp_file(old)

        self._history.append(result)
        self._live_frame_count += 1

        logger.info(
            "Frame #%d: pred=%s  P(ad)=%.1f%%  uncertain=%s  fsm_action=%s",
            self._live_frame_count, result.pred_label, result.prob_ad * 100,
            result.uncertain, result.fsm_action,
        )

        # Act on FSM decision
        if result.fsm_action == "mute":
            self._server.mute()
        elif result.fsm_action == "unmute":
            self._server.unmute()

        if self._missed_ad_playing():
            self._select_missed_ad()  # the new frame joins the range
        self._render_grid()
        self._update_status()

    def _on_frame_bulk(self, frame_data: FrameData):
        if not self._bulk_capturing:
            return

        # Save to screenshots/ with microsecond precision to avoid collisions
        # from rapid captures (e.g. interval spinner taps).
        from datetime import datetime
        now = datetime.now()
        fname = now.strftime("%Y%m%d_%H%M%S") + f"_{now.microsecond:06d}.jpg"
        path = os.path.join(self.args.screenshot_dir, fname)
        os.makedirs(self.args.screenshot_dir, exist_ok=True)
        with open(path, "wb") as f:
            f.write(frame_data.image_bytes)

        timestamp = frame_data.timestamp or now.isoformat()
        try:
            self._store.add_screenshot(path, timestamp, source="extension")
        except Exception:
            logger.warning("Duplicate frame dropped: %s", fname)
            os.remove(path)
            return
        self._bulk_session_count += 1

        # Append to session-local list (not a full DB reload) so existing
        # thumbnails don't shift. The capturing grid renders from this list.
        self._bulk_capture_items.append(FrameResult(
            path=path,
            captured_at=timestamp,
            pred_label=None,
            prob_ad=None,
            probs=None,
            uncertain=False,
            fsm_action=None,
            relabeled=False,
            user_label=None,
        ))

        self._render_grid()
        self._update_status()

    def _on_override(self, muted: bool):
        if muted:
            self._pending_user_muted = True
        else:
            self._pending_user_unmuted = True

    def _on_connection_changed(self, connected: bool):
        logger.info("Extension %s", "connected" if connected else "disconnected")
        if connected and self._mode == MODE_LIVE and self._pipeline:
            logger.info(
                "Telling extension to capture every %.1fs", self.args.interval
            )
            self._server.set_mode("active", interval_sec=self.args.interval)
        elif not connected:
            self._pending_user_unmuted = False
            self._pending_user_muted = False
            if self._bulk_capturing:
                self._bulk_capturing = False
        self._update_status()

    # ── Bulk data loading ─────────────────────────────────────────────────────

    def _reload_bulk_data(self, clear_selection: bool = True):
        self._bulk_all_rows = self._store.get_all()
        # Auto-purge missing files
        missing = [r["filename"] for r in self._bulk_all_rows
                   if not os.path.isfile(r["filename"])]
        if missing:
            self._store.delete_screenshots(missing)
            missing_set = set(missing)
            self._bulk_all_rows = [
                r for r in self._bulk_all_rows if r["filename"] not in missing_set
            ]
        self._apply_bulk_filter(clear_selection=clear_selection)

    def _apply_bulk_filter(self, _text=None, clear_selection: bool = True):
        fval = self._filter_combo.currentText()
        search = self._search_input.text().strip()

        rows = self._bulk_all_rows
        label_filter = FILTER_TO_LABEL.get(fval)
        if label_filter == "unlabeled":
            rows = [r for r in rows if r["label"] is None]
        elif label_filter is not None:
            rows = [r for r in rows if r["label"] == label_filter]
        if search:
            rows = [r for r in rows if search in r["filename"]]

        if self._sort_combo.currentText() == "Suspicious first" and self._model_path:
            if not self._score_cache:
                try:
                    self._score_cache = score_labeled_frames(self.args.db, self._model_path)
                except Exception:
                    logger.exception("score_labeled_frames failed; falling back to newest-first")
                    self._score_cache = {}
            self._bulk_filtered_rows = sorted(
                rows,
                key=lambda r: self._score_cache.get(r["id"], (float('inf'), None))[0],
            )
            self._bulk_n_scored = sum(1 for r in rows if r["id"] in self._score_cache)
            self._bulk_n_unscored = len(rows) - self._bulk_n_scored
        else:
            self._bulk_filtered_rows = list(reversed(rows))  # newest first
            self._bulk_n_scored = 0
            self._bulk_n_unscored = 0

        # Clamp page
        max_page = max(0, self._bulk_total_pages() - 1)
        self._bulk_page = min(self._bulk_page, max_page)
        if clear_selection:
            self._sel.clear()
        self._render_grid()
        self._update_status()

    def _clear_search(self):
        self._search_input.clear()
        self._apply_bulk_filter()

    # ── Bulk pagination ───────────────────────────────────────────────────────

    def _bulk_page_size(self) -> int:
        grid_width = max(self._scroll_area.viewport().width(), 600)
        grid_height = max(self._scroll_area.viewport().height(), 200)
        n_cols = max(1, (grid_width - GRID_MARGIN * 2) // CELL_W)
        n_rows = max(1, (grid_height - GRID_MARGIN * 2) // CELL_H)
        return n_cols * n_rows

    def _bulk_total_pages(self) -> int:
        ps = self._bulk_page_size()
        return max(1, math.ceil(len(self._bulk_filtered_rows) / ps))

    def _bulk_current_page_rows(self) -> list[dict]:
        ps = self._bulk_page_size()
        start = self._bulk_page * ps
        return self._bulk_filtered_rows[start:start + ps]

    def _prev_page(self):
        if self._bulk_page > 0:
            self._bulk_page -= 1
            self._sel.clear()
            self._render_grid()
            self._update_status()

    def _next_page(self):
        if self._bulk_page < self._bulk_total_pages() - 1:
            self._bulk_page += 1
            self._sel.clear()
            self._render_grid()
            self._update_status()

    # ── Helpers for visible items ─────────────────────────────────────────────

    def _live_display_items(self) -> list[FrameResult]:
        """Newest-first frames for the desktop grid (frozen while selecting)."""
        return self._live_display.visible(self._history)

    def _sel_key(self, result: FrameResult) -> str:
        """Selection key for a frame.

        Live frames are keyed by frame id because their first relabel moves
        the file; Training Data frames never move, and their path is the DB key.
        """
        return result.frame_id if self._mode == MODE_LIVE else result.path

    def _on_selection_changed(self):
        self._sync_live_display()
        self._update_live_controls()

    def _sync_live_display(self):
        """Hold the live grid still while anything is selected, so clicks land.

        The exception is a missed ad that's still playing: its range grows
        with every frame, so the grid keeps running to show it. When the ad
        is over the grid holds still with the whole range in view.
        """
        hold = (self._mode == MODE_LIVE and self._sel.count() > 0
                and not self._missed_ad_playing())
        if hold and not self._live_display.frozen:
            self._live_display.freeze(self._history, self._live_frame_count,
                                      at_least=self._frames_to_hold())
            if self._missed_ad is not None:
                self._select_missed_ad()  # now that its older frames are on screen
                self._scroll_to_missed_ad_start = True
        elif not hold and self._live_display.frozen:
            self._live_display.thaw(self._history)
            self._start_catch_up()

    def _start_catch_up(self):
        """Move the frames that arrived while the grid was held into it, a few at a time."""
        waiting = len(self._live_display.new_frames(self._history))
        if not self._live_display.catching_up or waiting == 0:
            return
        steps = min(waiting, CATCH_UP_MAX_STEPS)
        self._catch_up_frames_per_step = math.ceil(waiting / steps)
        self._catch_up_timer.start(CATCH_UP_DURATION_MS // steps)

    def _catch_up_step(self):
        if self._mode == MODE_LIVE:
            self._live_display.advance(self._history, self._catch_up_frames_per_step)
        else:
            self._live_display.finish_catching_up()
        if not self._live_display.catching_up:
            self._catch_up_timer.stop()
        self._render_grid()
        self._update_status()  # the strip drains

    def _frames_to_hold(self) -> int:
        """Enough of the newest frames to show the whole missed ad and a little before it."""
        if self._missed_ad is None:
            return 0
        start, _ = self._missed_ad.bounds(self._history)
        return len(self._history) - start + MISSED_AD_CONTEXT_FRAMES

    def _update_live_controls(self):
        """Show the Monitor controls bar and keep it in step with the app (see monitor_bar)."""
        live = self._mode == MODE_LIVE
        self._live_controls.setVisible(live)
        self._live_strip.setVisible(live)
        if not live:
            return
        spec = bar_spec(self._monitor_state())
        for button, button_spec in (
                (self._missed_ad_btn, spec.flow),
                (self._wrong_mute_btn, spec.wrong_mute),
                (self._cancel_override_btn, spec.cancel_override),
                (self._escape_btn, spec.escape),
                (self._retrain_btn, spec.retrain)):
            _apply_button_spec(button, button_spec)
        self._paused_label.setVisible(spec.notice is not None)
        self._paused_label.setText(spec.notice or "")
        waiting = self._live_display.frozen or self._live_display.catching_up
        self._live_strip.show_frames(
            self._live_display.strip_frames(self._history) if waiting else None)

    def _monitor_state(self) -> MonitorState:
        """Everything the bar and the header depend on, at this moment."""
        fsm = self._pipeline.fsm if self._pipeline else None
        rng = self._missed_ad
        if rng is None:
            flow = Flow.NONE
        else:
            flow = Flow.AD_PLAYING if rng.is_open else Flow.AD_OVER
        return MonitorState(
            mute_mode=fsm.mode if fsm else MuteMode.UNMUTED,
            flow=flow,
            grid_held=self._live_display.frozen,
            paused=fsm is not None and fsm.paused,
            connected=self._server.extension.connected,
            monitoring=fsm is not None,
            has_frames=bool(self._history),
            wrong_mute_available=fsm is not None and self._fixable_mute_episode() is not None,
            training=self._training.state == TRAINING_RUNNING,
            override_seconds_left=(
                round(fsm.override_frames_remaining() * self.args.interval) if fsm else 0),
            missed_ad_frames=len(rng.frames(self._history)) if rng else 0,
        )

    def _on_flow_button(self):
        """The bar's first button: Missed ad, then Ad over, then Mark as ad."""
        if self._monitor_state().flow == Flow.AD_OVER:
            self._run_correction(self._mark_missed_ad)
        else:
            self._on_missed_ad_key()

    def _on_missed_ad_key(self):
        """M / the Missed ad button: start a range, or end the one that's playing."""
        if self._missed_ad is None:
            self._run_correction(self._start_missed_ad)
        elif self._missed_ad_playing():
            self._run_correction(self._end_missed_ad)

    def _missed_ad_playing(self) -> bool:
        """A missed-ad range whose end still follows the newest frame."""
        return self._missed_ad is not None and self._missed_ad.is_open

    def _visible_keys(self) -> list[str]:
        """Return ordered list of selection keys for currently visible items."""
        if self._mode == MODE_LIVE:
            return [r.frame_id for r in self._live_display_items()]
        elif self._bulk_capturing:
            return [r.path for r in reversed(self._bulk_capture_items)]
        else:
            return [r["filename"] for r in self._bulk_current_page_rows()]

    def _visible_items(self) -> list[FrameResult]:
        """Return ordered list of FrameResult for currently visible items."""
        if self._mode == MODE_LIVE:
            return self._live_display_items()
        elif self._bulk_capturing:
            return list(reversed(self._bulk_capture_items))
        else:
            return [self._row_to_result(r) for r in self._bulk_current_page_rows()]

    def _row_to_result(self, row: dict) -> FrameResult:
        """Convert a DB row to a FrameResult for display in FrameThumb."""
        label = row.get("label")
        score = self._score_cache.get(row["id"])
        prob_ad = score[1] if score is not None else None
        return FrameResult(
            path=row["filename"],
            captured_at=row.get("captured_at", ""),
            pred_label=label,
            prob_ad=prob_ad,
            probs=None,
            uncertain=False,
            fsm_action=None,
            relabeled=label is not None,
            user_label=label,
        )

    # ── Grid rendering ────────────────────────────────────────────────────────

    def _render_grid(self):
        if self._rebuild_would_break_a_drag():
            self._render_pending = True  # caught up on release
            return
        self._render_pending = False
        # Stop running animations and remove old widgets
        for anim in self._animations:
            anim.stop()
        self._animations.clear()
        for w in self._grid_children:
            w.setParent(None)
            w.deleteLater()
        self._grid_children.clear()

        if self._mode == MODE_LIVE:
            self._render_live_grid()
        elif self._bulk_capturing:
            self._render_bulk_capturing_grid()
        else:
            self._render_bulk_browse_grid()

    def _render_live_grid(self):
        """Live mode: newest at top, fill right-to-left, slide-down animation.

        The top row fills right-to-left: empty cells get dashed placeholders,
        and each new frame replaces the rightmost placeholder. Nothing moves
        sideways. A new placeholder row (with slide-down animation) is created
        only when the previous row is completely full.
        """
        if not self._pipeline:
            msg = QLabel(
                "No model loaded.\n\n"
                "Go to Training Data, capture at least a hundred frames of each "
                "type, and label them.\n"
                "Then use Train Model to train a classifier and come back here."
            )
            msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            msg.setWordWrap(True)
            msg.setFont(QFont("Helvetica", 14))
            msg.setStyleSheet("color: #95a5a6;")
            msg.setGeometry(
                GRID_MARGIN, GRID_MARGIN,
                max(self._scroll_area.viewport().width() - GRID_MARGIN * 2, 300),
                200,
            )
            msg.setParent(self._grid_surface)
            msg.show()
            self._grid_children.append(msg)
            self._grid_surface.setMinimumHeight(GRID_MARGIN * 2 + 200)
            self._grid_shown_ids = None
            return

        grid_width = max(self._scroll_area.viewport().width(), 600)
        n_cols = max(1, (grid_width - GRID_MARGIN * 2) // CELL_W)

        items = self._visible_items()
        n = len(items)
        # Held, the layout stays as it was when it froze, so no frame moves
        # under the pointer; catching up, it follows the frames shown so far.
        frame_count = self._live_display.layout_frame_count(self._live_frame_count, self._history)
        if n == 0:
            n_placeholders = n_cols
        else:
            phase = frame_count % n_cols
            n_placeholders = (n_cols - phase) % n_cols
        total_cells = n + n_placeholders

        # Slide-down triggers when the previous render had a completely full
        # top row (0 placeholders) and this render created a new row of them.
        # _prev_n_placeholders starts at -1 (sentinel) so the first render
        # never triggers a slide.
        # Not while held or catching up: a catch-up step comes faster than a slide.
        slide_down = (
            not self._live_display.frozen
            and not self._live_display.catching_up
            and self._prev_n_placeholders == 0
            and n_placeholders > 0
            and n > 1
        )
        self._prev_n_placeholders = n_placeholders

        n_rows = max(1, math.ceil(total_cells / n_cols))
        self._grid_surface.setMinimumHeight(
            GRID_MARGIN * 2 + n_rows * CELL_H
        )

        now = time.monotonic()
        for cell in range(total_cells):
            row, col = divmod(cell, n_cols)
            x = GRID_MARGIN + col * CELL_W
            y = GRID_MARGIN + row * CELL_H

            if cell < n_placeholders:
                widget = PlaceholderThumb(parent=self._grid_surface)
                widget.move(x, y)
            else:
                item_idx = cell - n_placeholders
                result = items[item_idx]
                widget = FrameThumb(
                    result, idx=item_idx,
                    selected=self._sel.is_selected(self._sel_key(result)),
                    parent=self._grid_surface,
                )
                widget.pressed.connect(self._on_thumb_pressed)
                widget.dragged.connect(self._on_thumb_dragged)
                widget.released.connect(self._on_thumb_released)
                self._fade_in_if_new(widget, now)

                if slide_down:
                    start = QPoint(x, y - CELL_H)
                    widget.move(start)
                    anim = QPropertyAnimation(widget, b"pos")
                    anim.setDuration(SLIDE_DURATION_MS)
                    anim.setStartValue(start)
                    anim.setEndValue(QPoint(x, y))
                    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                    anim.start()
                    self._animations.append(anim)
                else:
                    widget.move(x, y)

            widget.show()
            self._grid_children.append(widget)

        self._grid_shown_ids = {r.frame_id for r in items}
        self._fade_started = {
            fid: t for fid, t in self._fade_started.items() if now - t < FADE_S}

        if self._scroll_to_missed_ad_start:
            self._scroll_to_missed_ad_start = False
            # After layout settles, so the scroll area knows the grid's new height.
            QTimer.singleShot(0, self._show_missed_ad_start)

    def _fade_in_if_new(self, widget: "FrameThumb", now: float):
        """Fade a frame in when it first appears, continuing across redraws."""
        frame_id = widget.result.frame_id
        if (self._grid_shown_ids is not None and frame_id not in self._grid_shown_ids
                and frame_id not in self._fade_started):
            self._fade_started[frame_id] = now
        elapsed = now - self._fade_started.get(frame_id, now - FADE_S)
        if elapsed < FADE_S:
            _fade(widget, elapsed / FADE_S, 1.0, FADE_S - elapsed)

    def _show_missed_ad_start(self):
        """Scroll the held grid so a long missed ad's start (its oldest frame) is in view."""
        if self._missed_ad is None:
            return
        start_id = self._missed_ad.frames(self._history)[0].frame_id
        for widget in self._grid_children:
            if isinstance(widget, FrameThumb) and widget.result.frame_id == start_id:
                self._scroll_area.ensureWidgetVisible(widget)
                return

    def _render_bulk_capturing_grid(self):
        """Bulk Capture while capturing: same fill-right-to-left as live mode.

        Uses _bulk_capture_items (session-local append-only list) instead of
        the full DB so that existing thumbnails never shift when a new frame
        arrives. Items are reversed for display (newest first, closest to
        placeholders) — identical to live mode's reversed(self._history).
        """
        grid_width = max(self._scroll_area.viewport().width(), 600)
        n_cols = max(1, (grid_width - GRID_MARGIN * 2) // CELL_W)

        # Reversed so newest is first (index 0), matching live mode.
        # New frames append to _bulk_capture_items, so they appear at
        # index 0 after reversal and fill the rightmost placeholder.
        items = list(reversed(self._bulk_capture_items))
        n = len(items)

        if n == 0:
            total_cells = n_cols
        elif n % n_cols == 0:
            total_cells = n
        else:
            total_cells = ((n - 1) // n_cols + 1) * n_cols
        n_placeholders = total_cells - n

        slide_down = (
            self._prev_n_placeholders == 0
            and n_placeholders > 0
            and n > 1
        )
        self._prev_n_placeholders = n_placeholders

        n_rows = max(1, math.ceil(total_cells / n_cols))
        self._grid_surface.setMinimumHeight(
            GRID_MARGIN * 2 + n_rows * CELL_H
        )

        for cell in range(total_cells):
            row, col = divmod(cell, n_cols)
            x = GRID_MARGIN + col * CELL_W
            y = GRID_MARGIN + row * CELL_H

            if cell < n_placeholders:
                widget = PlaceholderThumb(parent=self._grid_surface)
                widget.move(x, y)
            else:
                item_idx = cell - n_placeholders
                result = items[item_idx]
                widget = FrameThumb(
                    result, idx=item_idx,
                    selected=self._sel.is_selected(self._sel_key(result)),
                    parent=self._grid_surface,
                )
                widget.pressed.connect(self._on_thumb_pressed)
                widget.dragged.connect(self._on_thumb_dragged)
                widget.released.connect(self._on_thumb_released)

                if slide_down:
                    start = QPoint(x, y - CELL_H)
                    widget.move(start)
                    anim = QPropertyAnimation(widget, b"pos")
                    anim.setDuration(SLIDE_DURATION_MS)
                    anim.setStartValue(start)
                    anim.setEndValue(QPoint(x, y))
                    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                    anim.start()
                    self._animations.append(anim)
                else:
                    widget.move(x, y)

            widget.show()
            self._grid_children.append(widget)

    def _render_bulk_browse_grid(self):
        """Bulk Capture browsing: standard left-to-right, top-to-bottom."""
        grid_width = max(self._scroll_area.viewport().width(), 600)
        n_cols = max(1, (grid_width - GRID_MARGIN * 2) // CELL_W)

        page_rows = self._bulk_current_page_rows()
        items = [self._row_to_result(r) for r in page_rows]

        n_rows = max(1, math.ceil(len(items) / n_cols)) if items else 1
        self._grid_surface.setMinimumHeight(
            GRID_MARGIN * 2 + n_rows * CELL_H
        )

        if not items:
            lbl = QLabel("No images to display.")
            lbl.setStyleSheet("color: #7f8c8d;")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setParent(self._grid_surface)
            lbl.move(GRID_MARGIN, GRID_MARGIN + 60)
            lbl.resize(grid_width - GRID_MARGIN * 2, 40)
            lbl.show()
            self._grid_children.append(lbl)
            return

        for i, result in enumerate(items):
            row, col = divmod(i, n_cols)
            x = GRID_MARGIN + col * CELL_W
            y = GRID_MARGIN + row * CELL_H

            widget = FrameThumb(
                result, idx=i,
                selected=self._sel.is_selected(self._sel_key(result)),
                parent=self._grid_surface,
            )
            widget.pressed.connect(self._on_thumb_pressed)
            widget.dragged.connect(self._on_thumb_dragged)
            widget.released.connect(self._on_thumb_released)
            widget.move(x, y)
            widget.show()
            self._grid_children.append(widget)

        # Update page controls
        self._page_label.setText(
            f"Page {self._bulk_page + 1}/{self._bulk_total_pages()}"
        )
        self._btn_prev.setEnabled(self._bulk_page > 0)
        self._btn_next.setEnabled(
            self._bulk_page < self._bulk_total_pages() - 1
        )

    # ── Thumbnail click handling ──────────────────────────────────────────────

    def _on_thumb_pressed(self, idx: int, shift: bool, toggle: bool):
        """The mouse went down on a tile: until it's released, the grid isn't
        rebuilt, since the pressed tile must live to receive the drag."""
        self._pointer_down = True
        self._on_thumb_clicked(idx, shift, toggle)

    def _on_thumb_released(self):
        self._pointer_down = False
        if self._render_pending:
            self._render_grid()

    def _rebuild_would_break_a_drag(self) -> bool:
        if self._pointer_down and not self._left_button_down():
            self._pointer_down = False  # a release we never saw, e.g. after switching apps
        return self._pointer_down

    @staticmethod
    def _left_button_down() -> bool:
        return bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton)

    def _on_thumb_clicked(self, idx: int, shift: bool = False, toggle: bool = False):
        """A press on a tile: click, shift-click or ⌘-click (see SelectionManager)."""
        in_missed_ad = self._mode == MODE_LIVE and self._missed_ad is not None
        # A missed ad is one unbroken block, so ⌘ acts like a plain click there.
        self._sel.click(idx, self._visible_keys(), shift=shift,
                        toggle=toggle and not in_missed_ad)
        self._after_user_selection()

    def _on_thumb_dragged(self, global_pos: QPoint):
        """Dragging from a pressed tile selects the run to the tile under the pointer."""
        self._autoscroll(global_pos)
        thumb = self._thumb_at(global_pos)
        if thumb is not None:
            self._sel.drag_to(thumb.idx, self._visible_keys())
            self._after_user_selection()

    def _after_user_selection(self):
        if self._mode == MODE_LIVE and self._missed_ad is not None:
            self._missed_ad_follows_selection()
        # In place, not a rebuild: a drag needs the pressed tile to stay alive.
        self._refresh_selection_marks()
        self._update_status()

    def _missed_ad_follows_selection(self):
        """The selection is the missed ad: its oldest and newest frames are the range's ends."""
        ids = [r.frame_id for r in self._history if r.frame_id in self._sel.selected]
        if ids:
            self._missed_ad.set_frames(self._history, ids[0], ids[-1])
        self._select_missed_ad(anchor_at_newest=False)

    def _refresh_selection_marks(self):
        for widget in self._grid_children:
            if isinstance(widget, FrameThumb):
                widget.set_selected(self._sel.is_selected(self._sel_key(widget.result)))

    def _thumb_at(self, global_pos: QPoint) -> Optional["FrameThumb"]:
        widget = self._grid_surface.childAt(self._grid_surface.mapFromGlobal(global_pos))
        while widget is not None and not isinstance(widget, FrameThumb):
            widget = widget.parentWidget()
        return widget

    def _autoscroll(self, global_pos: QPoint):
        """Dragging near the top or bottom of the grid scrolls it."""
        viewport = self._scroll_area.viewport()
        y = viewport.mapFromGlobal(global_pos).y()
        bar = self._scroll_area.verticalScrollBar()
        if y < AUTOSCROLL_MARGIN:
            bar.setValue(bar.value() - AUTOSCROLL_STEP)
        elif y > viewport.height() - AUTOSCROLL_MARGIN:
            bar.setValue(bar.value() + AUTOSCROLL_STEP)

    def _select_missed_ad(self, anchor_at_newest: bool = True):
        """Select exactly the missed-ad range's frames that the grid shows.

        When Hush picks the range itself, the anchor goes on its newest frame,
        so one shift-click on the true first frame fixes the start.
        """
        shown = set(self._visible_keys())
        ids = [f.frame_id for f in self._missed_ad.frames(self._history) if f.frame_id in shown]
        self._sel.replace(ids)
        if anchor_at_newest and ids:
            self._sel.set_anchor(ids[-1])

    # ── Relabeling ────────────────────────────────────────────────────────────

    def _relabel_selected(self, label: str):
        if self._sel.count() == 0:
            return

        if self._mode == MODE_LIVE:
            self._relabel_selected_live(label)
        else:
            self._relabel_selected_bulk(label)

    def _relabel_selected_live(self, label: str):
        """Relabel selected frames in Live mode — save to screenshots/ and DB."""
        if not self._pipeline:
            return
        selected = self._sel.selected
        frames = [r for r in self._history if r.frame_id in selected]
        self._last_correction = self._pipeline.relabel_frames(frames, label)
        self._sel.clear()  # labeling is done with these frames: the grid catches up
        self._render_grid()
        self._update_status()

    def _relabel_selected_bulk(self, label: str):
        """Relabel selected frames in Bulk mode — update DB labels."""
        selected = set(self._sel.selected)
        filenames = list(selected)

        # Record old labels for undo
        old_labels = {
            r["filename"]: r["label"]
            for r in self._bulk_all_rows
            if r["filename"] in selected
        }
        self._undo_stack.append((filenames, old_labels))

        self._store.set_labels_bulk(filenames, label)

        # Update in-memory rows (browse mode)
        for r in self._bulk_all_rows:
            if r["filename"] in selected:
                r["label"] = label

        # Update in-memory items (capture mode — _bulk_capture_items is the
        # source of truth while capturing; _bulk_all_rows isn't populated yet)
        for item in self._bulk_capture_items:
            if item.path in selected:
                item.user_label = label
                item.relabeled = True  # gates border-color in FrameThumb

        # Keep the selection, minus anything the filter now hides: the next
        # keypress must never relabel frames that aren't on screen.
        self._apply_bulk_filter(clear_selection=False)
        self._sel.retain(self._visible_keys())
        self._render_grid()

    def _delete_selected(self):
        """Delete selected frames in Bulk mode — remove from disk and DB."""
        selected = set(self._sel.selected)
        filenames = list(selected)

        for f in filenames:
            try:
                os.remove(f)
            except FileNotFoundError:
                pass

        self._store.delete_screenshots(filenames)
        self._bulk_all_rows = [
            r for r in self._bulk_all_rows if r["filename"] not in selected
        ]
        self._sel.clear()
        self._apply_bulk_filter()

    def _undo(self):
        """Undo the last label action: the last correction in Monitor mode,
        the last bulk relabel in Training Data mode."""
        if self._mode == MODE_LIVE:
            self._run_correction(self._undo_correction)
            return
        if not self._undo_stack:
            return

        filenames, old_labels = self._undo_stack.pop()
        to_clear = [f for f, lbl in old_labels.items() if lbl is None]
        if to_clear:
            self._store.clear_labels_bulk(to_clear)
        for lbl in ("ad", "content", "neither", "ignore"):
            subset = [f for f, old in old_labels.items() if old == lbl]
            if subset:
                self._store.set_labels_bulk(subset, lbl)

        self._reload_bulk_data()

    # ── Zoom ──────────────────────────────────────────────────────────────────

    def _open_zoom_for_last_clicked(self):
        keys = self._visible_keys()
        if self._sel.anchor not in keys:
            return
        self._open_zoom(self._visible_items(), keys.index(self._sel.anchor))

    def _open_zoom(self, items: list[FrameResult], start_idx: int):
        zoom = ZoomWindow(items, start_idx, parent=self)
        zoom.relabeled.connect(
            lambda idx, label: self._on_zoom_relabel(items, idx, label)
        )
        zoom.deleted.connect(
            lambda idx: self._on_zoom_delete(items, idx)
        )
        zoom.navigated.connect(self._on_zoom_navigate)
        zoom.undo_requested.connect(self._undo)
        zoom.exec()

    def _on_zoom_navigate(self, result: FrameResult):
        """Sync background grid selection to the frame currently shown in zoom."""
        keys = self._visible_keys()
        key = self._sel_key(result)
        if key in keys:
            idx = keys.index(key)
            self._sel.clear()
            self._sel.click(idx, keys)
        else:
            self._sel.clear()
        self._render_grid()

    def _on_zoom_relabel(self, items: list[FrameResult], idx: int, label: str):
        if idx < 0 or idx >= len(items):
            return
        item = items[idx]

        if self._mode == MODE_LIVE:
            if self._pipeline:
                self._pipeline.relabel_frames([item], label)
        else:
            old_label = next(
                (r["label"] for r in self._bulk_all_rows if r["filename"] == item.path),
                None,
            )
            self._undo_stack.append(([item.path], {item.path: old_label}))
            self._store.set_label(item.path, label)
            self._reload_bulk_data()

        self._render_grid()

    def _on_zoom_delete(self, items: list[FrameResult], idx: int):
        if self._mode != MODE_BULK:
            return
        if idx < 0 or idx >= len(items):
            return
        item = items[idx]

        try:
            os.remove(item.path)
        except FileNotFoundError:
            pass

        self._store.delete_screenshots([item.path])
        items.pop(idx)

        deleted = {item.path}
        self._bulk_all_rows = [
            r for r in self._bulk_all_rows if r["filename"] not in deleted
        ]
        self._apply_bulk_filter()

    # ── Status display ────────────────────────────────────────────────────────

    def _update_status(self):
        if self._mode == MODE_LIVE:
            self._update_status_live()
        else:
            self._update_status_bulk()
        self._update_live_controls()
        if self._sandbox_bar:
            self._sandbox_bar.show_muted(self._server.extension.muted)
        self._publish_remote()

    # ── Phone remote ──────────────────────────────────────────────────────────

    def _sync_remote(self):
        """Start, stop or move the phone remote to match the current settings."""
        get = self._store.get_setting
        wanted = remote_port_to_use(
            cli_port=self.args.remote_port,
            enabled=setting_is_true(get(KEY_REMOTE_ENABLED, '')),
            port=int(get(KEY_REMOTE_PORT, '') or DEFAULT_REMOTE_PORT),
        )
        running = self._remote.port if self._remote else None
        if wanted == running:
            return
        if self._remote:
            logger.info("Stopping phone remote on port %d", self._remote.port)
            self._remote.stop()
            self._remote = None
        if wanted is not None:
            self._remote = RemoteServer(
                wanted,
                on_command=lambda name, args: self._bridge.remote_command.emit(name, args),
            )
            self._remote.start()
            self._publish_remote()

    def _remote_status_text(self) -> str:
        """Status-bar suffix: where to point the phone, or why you can't."""
        if not self._remote:
            return ""
        if self._remote.failed:
            return f"  \u00b7  Phone remote: port {self._remote.port} unavailable"
        return f"  \u00b7  Phone: {remote_url(self._remote.port)}"

    def _publish_remote(self):
        if not self._remote:
            return
        if self._mode == MODE_LIVE:
            status = self._live_status_key()
            status_text = STATUS_STYLES[status][0]
        else:
            status, status_text = REMOTE_STATUS_NOT_MONITORING, REMOTE_STATUS_NOT_MONITORING
        self._remote.publish(RemoteSnapshot.from_monitor(
            status=status,
            status_text=status_text,
            history=self._history,
            last_correction=self._last_correction,
            can_fix_mute=self._fixable_mute_episode() is not None,
            can_start_missed_ad=self._can_start_missed_ad(),
            missed_ad=self._missed_ad,
            interval_s=self.args.interval,
            training=self._training,
        ))

    def _on_remote_command(self, name: str, args: dict):
        handlers = {
            CMD_WRONG_MUTE: self._fix_wrong_mute,
            CMD_UNDO: self._undo_correction,
            CMD_PAUSE: self._toggle_pause_live,
            CMD_RELABEL: self._relabel_frame_by_id,
            CMD_MISSED_AD_START: self._start_missed_ad,
            CMD_MISSED_AD_END: self._end_missed_ad,
            CMD_MISSED_AD_NUDGE: self._nudge_missed_ad,
            CMD_MISSED_AD_MARK: self._mark_missed_ad,
            CMD_MISSED_AD_CANCEL: self._cancel_missed_ad,
            CMD_RETRAIN: self._retrain,
        }
        handler = handlers.get(name)
        if handler is None:
            logger.warning("Unknown remote command: %s", name)
            return
        self._run_correction(handler, **args)

    def _run_correction(self, action: Callable, **args) -> bool:
        """Run a monitor correction from the phone or the desktop.

        Corrections only make sense while monitoring with a model loaded.
        Afterwards the grid, the desktop status and the phone all refresh.
        Returns whether the action ran.
        """
        if self._mode != MODE_LIVE or not self._pipeline:
            logger.info("Ignoring %s: not monitoring", getattr(action, "__name__", action))
            return False
        had_missed_ad = self._missed_ad is not None
        action(**args)
        if self._missed_ad is not None:
            self._select_missed_ad()  # the desktop mirrors the range, whoever moved it
        elif had_missed_ad:
            self._sel.clear()  # marked or cancelled, here or on the phone
        self._sync_live_display()  # e.g. Ad over: the grid now holds still
        self._render_grid()
        self._update_status()
        return True

    def _fixable_mute_episode(self) -> Optional[list[FrameResult]]:
        """The mute Wrong mute would fix: the last one, uncorrected, and still current.

        Current means Hush is still muted, or unmuted on its own less than
        WRONG_MUTE_GRACE_S ago. Wrong mute's job is to bring the sound back
        and label the mute in one go; once the sound is back, selecting the
        frames and pressing C does the labeling just as well.
        """
        episode = last_mute_episode(self._history)
        if episode is None or _mute_frame_id(episode) == self._corrected_mute_id:
            return None
        frames_after = next(i for i, f in enumerate(reversed(self._history)) if f is episode[-1])
        # The first frame after the episode is the one that unmuted.
        if frames_after and (frames_after - 1) * self.args.interval >= WRONG_MUTE_GRACE_S:
            return None
        return episode

    def _fix_wrong_mute(self):
        episode = self._fixable_mute_episode()
        if episode is None:
            logger.info("Wrong mute: no uncorrected mute episode in history")
            return
        if self._pipeline.fsm.muted:
            self._server.unmute()
        # Even if Hush has unmuted on its own since: it misread the screen,
        # so it stays wary until the content is steady.
        content_run = frames_for_seconds(WRONG_MUTE_HOLD_S, self.args.interval)
        self._pipeline.fsm.hold_unmuted(content_run)
        logger.info("Wrong mute: override until %d content frames in a row (%d s)",
                    content_run, WRONG_MUTE_HOLD_S)
        self._last_correction = self._pipeline.relabel_frames(episode, "content")
        self._corrected_mute_id = _mute_frame_id(episode)
        logger.info(
            "Wrong mute: marked %d frames as content (%s to %s)",
            len(episode), episode[0].captured_at, episode[-1].captured_at,
        )

    def _cancel_override(self):
        """Cancel override: end an unmuted override now, whatever started it."""
        fsm = self._pipeline.fsm
        hold = fsm.hold
        fsm.cancel_override()
        if hold is not None:
            self._log_hold_end(hold)
        else:
            logger.info("Override cancelled by the user")

    def _log_hold_end(self, hold: HoldStats):
        """Evidence for tuning WRONG_MUTE_HOLD_S: how long holds last, and what they rode out."""
        logger.info(
            "Wrong-mute override ended by %s after %d frames (%.0f s): longest content run %d "
            "of %d needed, longest ad run ignored %d",
            hold.ended_by, hold.frames, hold.frames * self.args.interval,
            hold.longest_content_run, hold.content_run, hold.longest_ad_run,
        )

    def _undo_correction(self):
        if self._last_correction is None:
            logger.info("Undo: nothing to undo")
            return
        self._pipeline.undo_correction(self._last_correction)
        logger.info("Undo: restored %d frames", len(self._last_correction.frames))
        self._last_correction = None
        self._corrected_mute_id = None  # let Wrong mute be used again

    def _relabel_frame_by_id(self, frame_id: str, label: str):
        result = next((r for r in self._history if r.frame_id == frame_id), None)
        if result is None:
            logger.info("Relabel: frame %s is no longer in history", frame_id)
            return
        self._last_correction = self._pipeline.relabel_frames([result], label)

    # ── Missed ad ─────────────────────────────────────────────────────────────

    def _can_start_missed_ad(self) -> bool:
        return can_start_missed_ad(self._monitor_state())

    def _start_missed_ad(self):
        if not self._can_start_missed_ad():
            logger.info("Missed ad: not started (one is open, no frames, or Hush has muted)")
            return
        self._missed_ad = MissedAdRange(self._history, self.args.interval)
        # Same path as a manual mute in the browser: the FSM holds the mute
        # until it's manually unmuted.
        self._missed_ad_muted = True
        self._server.mute()
        self._pending_user_muted = True
        start, end = self._missed_ad.bounds(self._history)
        logger.info("Missed ad: range opened, start guessed by %s, %d frames back",
                    self._missed_ad.guess_method, end - start)

    def _end_missed_ad(self):
        """The ad is over: fix the range's end if it's still moving, and unmute."""
        if self._missed_ad is None:
            return
        self._missed_ad.close(self._history)  # no-op once the end is pinned
        self._unmute_after_missed_ad()        # no-op unless Missed ad muted

    def _nudge_missed_ad(self, edge: str, delta: int):
        if self._missed_ad is not None:
            self._missed_ad.nudge(self._history, edge, delta)

    def _mark_missed_ad(self):
        if self._missed_ad is None:
            return
        rng = self._missed_ad
        self._end_missed_ad()
        frames = rng.frames(self._history)
        self._last_correction = self._pipeline.relabel_frames(frames, "ad")
        logger.info(
            "Missed ad marked: %d frames; start guess=%s, moved %s frames",
            len(frames), rng.guess_method, _signed(rng.start_moved_by(self._history)),
        )
        self._missed_ad = None

    def _cancel_missed_ad(self):
        if self._missed_ad is None:
            return
        self._unmute_after_missed_ad()
        self._missed_ad = None
        logger.info("Missed ad: range cancelled")

    def _unmute_after_missed_ad(self):
        """Undo the mute that Missed ad applied, through the manual-unmute path."""
        if not self._missed_ad_muted:
            return
        self._missed_ad_muted = False
        self._server.unmute()
        if self._pending_user_muted:
            # No frame arrived since the mute, so the FSM never saw it.
            self._pending_user_muted = False
        else:
            self._pending_user_unmuted = True

    # ── Retrain ───────────────────────────────────────────────────────────────

    def _retrain(self):
        if self._train_worker is not None:
            logger.info("Retrain: already training")
            return
        worker = TrainWorker(
            self.args.db,
            extractor_name=self._pipeline.extractor_name,
            model_out=default_model_path(self.args.models_dir),
            notes=RETRAIN_NOTES,
        )
        worker.progress.connect(self._on_retrain_progress)
        worker.succeeded.connect(self._on_retrain_finished)
        worker.failed.connect(self._on_retrain_failed)
        self._train_worker = worker
        self._training = RemoteTraining(state=TRAINING_RUNNING, text="Training: starting")
        logger.info("Retrain: started from the phone remote")
        worker.start()

    def _on_retrain_progress(self, stage: str, current: int, total: int):
        percent = round(100 * current / total) if total else 0
        self._training = RemoteTraining(
            state=TRAINING_RUNNING,
            text=f"Training: {TRAIN_STAGE_TEXT.get(stage, stage)} {percent}%",
        )
        self._publish_remote()

    def _on_retrain_finished(self, result):
        self._train_worker = None
        previous_auc = self._auc_of_model(self._model_path)
        self._load_model(result.model_path)
        self._store.set_setting(KEY_ACTIVE_MODEL, result.model_path)
        was = f" (was {previous_auc:.3f})" if previous_auc is not None else ""
        self._training = RemoteTraining(
            state=TRAINING_DONE,
            text=f"New model active: AUC {result.cv_auc_mean:.3f}{was}",
        )
        logger.info("Retrain: %s", self._training.text)
        self._update_status()

    def _on_retrain_failed(self, message: str):
        self._train_worker = None
        self._training = RemoteTraining(state=TRAINING_FAILED,
                                        text=f"Training failed: {message}")
        logger.error("Retrain: %s", message)
        self._update_status()

    def _describe_model(self) -> str:
        """Active model for the phone, e.g. 'classifier_20261121_1830 · AUC 0.950'."""
        name = os.path.splitext(os.path.basename(self._model_path))[0]
        auc = self._auc_of_model(self._model_path)
        return f"{name} \u00b7 AUC {auc:.3f}" if auc is not None else name

    def _auc_of_model(self, model_path: str) -> Optional[float]:
        """Cross-validated AUC recorded when this model was trained, if known."""
        if not model_path:
            return None
        target = os.path.abspath(model_path)
        for run in self._store.get_training_runs():
            if os.path.abspath(run["model_path"]) == target:
                return run["cv_auc_mean"]
        return None

    def _live_status_key(self) -> str:
        """The live monitor's state, shared by the desktop header and the phone."""
        return header_status(self._monitor_state())

    def _update_status_live(self):
        state_key = self._live_status_key()
        text, color = STATUS_STYLES[state_key]
        self._status_label.setText(text)
        self._status_label.setStyleSheet(f"color: {color};")

        # Action button — disabled when there is no model
        if not self._pipeline:
            self._action_btn.setText("\u23f8  Pause")
            self._action_btn.setEnabled(False)
            self._action_btn.setStyleSheet(
                "QPushButton { background: #2c3e50; color: #95a5a6; "
                "border: none; border-radius: 6px; padding: 6px 14px; }"
            )
        elif self._pipeline.fsm.paused:
            self._action_btn.setEnabled(True)
            self._action_btn.setText("\u25b6  Resume")
            self._action_btn.setStyleSheet(
                "QPushButton { background: #c0392b; color: white; "
                "border: none; border-radius: 6px; padding: 6px 14px; }"
                "QPushButton:hover { background: #e74c3c; }"
            )
        else:
            self._action_btn.setEnabled(True)
            self._action_btn.setText("\u23f8  Pause")
            self._action_btn.setStyleSheet(
                "QPushButton { background: #2c3e50; color: white; "
                "border: none; border-radius: 6px; padding: 6px 14px; }"
                "QPushButton:hover { background: #34495e; }"
            )

        # Info label
        if self._pipeline and self._history:
            last = list(self._history)[-1]
            self._info_label.setText(
                f"last: {last.pred_label} ({last.prob_ad:.0%} ad)"
                f"  \u00b7  ad streak: {self._pipeline.fsm.ad_streak}"
                f"  \u00b7  ok streak: {self._pipeline.fsm.ok_streak}"
            )
        else:
            self._info_label.setText("")

        # Status bar
        conn = "Connected" if self._server.extension.connected else "Disconnected"
        model = self._model_summary or "none"
        phone = self._remote_status_text()
        self._statusbar.showMessage(
            f"Extension: {conn}  \u00b7  "
            f"Frames: {len(self._history)}  \u00b7  Model: {model}{phone}"
            f"{self._correction_status_text()}"
        )

    def _correction_status_text(self) -> str:
        """Status-bar suffix: training progress or result, and the last correction."""
        parts = []
        if self._training.state != TRAINING_IDLE:
            parts.append(self._training.text)
        if self._last_correction is not None:
            n = len(self._last_correction.frames)
            parts.append(f"Marked {plural(n, 'frame')} as "
                         f"{self._last_correction.label} \u00b7 Ctrl+Z to undo")
        return "".join(f"  \u00b7  {p}" for p in parts)

    def _update_status_bulk(self):
        if not self._server.extension.connected:
            state_key = "DISCONNECTED"
        elif self._bulk_capturing:
            state_key = "CAPTURING"
        else:
            state_key = "IDLE"

        text, color = STATUS_STYLES[state_key]
        self._status_label.setText(text)
        self._status_label.setStyleSheet(f"color: {color};")

        # Action button
        connected = self._server.extension.connected
        if self._bulk_capturing:
            self._action_btn.setEnabled(True)
            self._action_btn.setText("\u25a0  Stop Capture")
            self._action_btn.setStyleSheet(
                "QPushButton { background: #c0392b; color: white; "
                "border: none; border-radius: 6px; padding: 6px 14px; }"
                "QPushButton:hover { background: #e74c3c; }"
            )
        elif connected:
            self._action_btn.setEnabled(True)
            self._action_btn.setText("\u25b6  Bulk Capture")
            self._action_btn.setStyleSheet(
                "QPushButton { background: #27ae60; color: white; "
                "border: none; border-radius: 6px; padding: 6px 14px; }"
                "QPushButton:hover { background: #2ecc71; }"
            )
        else:
            self._action_btn.setEnabled(False)
            self._action_btn.setText("\u25b6  Bulk Capture")
            self._action_btn.setStyleSheet(
                "QPushButton { background: #27ae60; color: #a8d5b5; "
                "border: none; border-radius: 6px; padding: 6px 14px; }"
            )

        # Info label — label stats
        total = len(self._bulk_all_rows)
        unlabeled = sum(1 for r in self._bulk_all_rows if r["label"] is None)
        n_ad = sum(1 for r in self._bulk_all_rows if r["label"] == "ad")
        n_content = sum(1 for r in self._bulk_all_rows if r["label"] == "content")
        sel_count = self._sel.count()
        sel_text = f"  \u00b7  {sel_count} selected" if sel_count else ""

        self._info_label.setText(
            f"{total} frames  \u00b7  {unlabeled} unlabeled"
            f"  \u00b7  {n_ad} ad  \u00b7  {n_content} content{sel_text}"
        )

        # Status bar
        conn = "Connected" if self._server.extension.connected else "Disconnected"
        showing = len(self._bulk_filtered_rows)
        if self._sort_combo.currentText() == "Suspicious first" and self._bulk_n_scored:
            if self._bulk_n_unscored:
                score_msg = (f"  \u00b7  Score: {self._bulk_n_scored} scored, "
                             f"{self._bulk_n_unscored} unscored (retrain to include)")
            else:
                score_msg = f"  \u00b7  Score: {self._bulk_n_scored} scored"
        else:
            score_msg = ""
        self._statusbar.showMessage(
            f"Extension: {conn}  \u00b7  "
            f"Showing: {showing}/{total}  \u00b7  "
            f"Session: {self._bulk_session_count} captured"
            f"{score_msg}"
        )

        # Page controls
        self._page_label.setText(
            f"Page {self._bulk_page + 1}/{self._bulk_total_pages()}"
        )
        self._btn_prev.setEnabled(self._bulk_page > 0)
        self._btn_next.setEnabled(
            self._bulk_page < self._bulk_total_pages() - 1
        )

    # ── Cleanup ───────────────────────────────────────────────────────────────

    def closeEvent(self, event):
        self._teardown_live()  # unmutes if muted, removes temp frames
        self._server.stop()
        if self._remote:
            self._remote.stop()
        event.accept()


# ── Entry point ───────────────────────────────────────────────────────────────

def enter_sandbox(args):
    """Point every path Hush writes to into a new sandbox directory.

    The starting model is looked up in the real database first, read-only.
    Raises SandboxPathError if any write path ends up outside the sandbox.
    """
    real_model = read_setting(args.db, KEY_ACTIVE_MODEL)
    if real_model and os.path.isfile(real_model):
        args.model = real_model
    paths = SandboxPaths.create()
    args.db = paths.db
    args.screenshot_dir = paths.screenshot_dir
    args.models_dir = paths.models_dir
    check_sandbox_paths(paths.root, [args.db, args.screenshot_dir, args.models_dir])
    args.sandbox_dir = paths.root
    logger.warning("SANDBOX: all data goes to %s", paths.root)
    logger.warning("SANDBOX:   database    %s", args.db)
    logger.warning("SANDBOX:   screenshots %s", args.screenshot_dir)
    logger.warning("SANDBOX:   models      %s", args.models_dir)
    logger.warning("SANDBOX: starting model %s (read only)", args.model)


def main():
    parser = argparse.ArgumentParser(
        description="Hush v2 — ad muting monitor with Chrome extension support.",
    )
    parser.add_argument(
        "--model", default="models/classifier.joblib",
        help="Trained model bundle (default: models/classifier.joblib)",
    )
    parser.add_argument(
        "--db", default="hush.db",
        help="SQLite database (default: hush.db)",
    )
    parser.add_argument(
        "--port", type=int, default=9099,
        help="Server port for extension communication (default: 9099)",
    )
    parser.add_argument(
        "--interval", type=float, default=DEFAULT_MONITOR_INTERVAL,
        help="Live monitor capture interval in seconds (default: 2)",
    )
    parser.add_argument(
        "--bulk-interval", type=int, default=DEFAULT_BULK_INTERVAL,
        dest="bulk_interval",
        help=f"Bulk capture interval in seconds (default: {DEFAULT_BULK_INTERVAL})",
    )
    parser.add_argument(
        "--mute-delay", type=int, default=2, dest="mute_delay",
        help="Consecutive ad frames before muting (default: 2)",
    )
    parser.add_argument(
        "--unmute-delay", type=int, default=3, dest="unmute_delay",
        help="Consecutive content frames before unmuting (default: 3)",
    )
    parser.add_argument(
        "--history-size", type=int, default=HISTORY_SIZE, dest="history_size",
        help=f"Frames kept in the live monitor history (default: {HISTORY_SIZE})",
    )
    parser.add_argument(
        "--remote-port", type=int, default=None, dest="remote_port",
        help="Run the phone remote on this port, overriding Settings; "
             "0 turns it off (default: use Settings)",
    )
    parser.add_argument(
        "--screenshot-dir", default="screenshots", dest="screenshot_dir",
        help="Where to save screenshots (default: screenshots/)",
    )
    parser.add_argument(
        "--sandbox", action="store_true",
        help="Try the app with synthetic frames. Everything it writes goes to a "
             "new /tmp/hush_sandbox_* directory; your real data is never touched.",
    )
    parser.set_defaults(models_dir=DEFAULT_MODELS_DIR, sandbox_dir=None)
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="[%(name)s] %(levelname)s: %(message)s",
    )
    if args.sandbox:
        try:
            enter_sandbox(args)
        except SandboxPathError as e:
            logger.error("Sandbox: %s. Refusing to start.", e)
            sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName("Hush")
    app.setWindowIcon(app_icon())
    app.setFont(QFont("Helvetica", 14))

    # Let Ctrl+C close the app gracefully.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    timer = QTimer()
    timer.start(200)
    timer.timeout.connect(lambda: None)

    window = HushApp(args)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
