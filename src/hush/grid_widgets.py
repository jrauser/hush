"""Frame tiles and the zoom view, shared by the Monitor grid and the Review window.

A tile shows a frame's image, its prediction (or label) as a colored border and
caption, and whether it's selected (a blue ring and check badge, drawn apart
from the prediction color).
"""

import os
from typing import Callable, Iterable, Optional

from PyQt6 import sip
from PyQt6.QtCore import QAbstractAnimation, QPoint, QPropertyAnimation, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPixmap, QPixmapCache
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QScrollArea,
    QVBoxLayout, QWidget,
)

from hush.frame_pipeline import LABEL_NAMES, FrameResult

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
TILE_W = THUMB_SIZE + 10    # a tile: image, caption and prediction border
CAPTION_H = 26              # the footer under the image
CAPTION_FONT_PT = 12
TAG_FONT_PT = 11
FRAME_ASPECT = 16 / 9       # browser video; a frame that differs is letterboxed
TILE_IMAGE_H = round(THUMB_SIZE / FRAME_ASPECT)
TILE_CHROME = 12            # border, margins, spacing and a little air
TILE_H = TILE_IMAGE_H + CAPTION_H + TILE_CHROME
GRID_PADDING = 4
CELL_W = TILE_W + 2 * SELECTION_SPACE + GRID_PADDING
CELL_H = TILE_H + 2 * SELECTION_SPACE + GRID_PADDING
GRID_MARGIN = 8
FADE_S = 0.25  # frames fade into the grid, and out of the strip, over this long
ZOOM_CAPTION_PT = 18
AUTOSCROLL_MARGIN = 40  # px from a grid's top or bottom where a drag scrolls it
AUTOSCROLL_STEP = 20    # px per pointer move

# The footer's status tag says what Hush has stored for a frame.
TAG_LABELED = "labeled"   # you labeled it
TAG_SAVED = "saved"       # Bulk capture stored it for labeling later


def thumbnail(path: str, width: int, height: int) -> QPixmap:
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


def fade(widget: QWidget, start: float, end: float, seconds: float, on_done=None):
    """Animate the widget's opacity from `start` to `end`.

    A fade to fully opaque removes the effect when it's done: a widget that
    keeps a graphics effect isn't moved when its scroll area scrolls, so a
    faded-in tile would stay put while the rest of the grid moved.
    """
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(start)
    widget.setGraphicsEffect(effect)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(max(1, round(seconds * 1000)))
    animation.setStartValue(start)
    animation.setEndValue(end)
    if end >= 1.0:
        animation.finished.connect(lambda: _drop_effect(widget))
    if on_done is not None:
        animation.finished.connect(on_done)
    animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


def _drop_effect(widget: QWidget):
    if not sip.isdeleted(widget):  # a redraw may have replaced the tile meanwhile
        widget.setGraphicsEffect(None)


def label_probability(result: FrameResult) -> Optional[float]:
    """The model's probability for the label the tile shows, if it has one."""
    label = result.display_label
    if result.probs is None or label not in LABEL_NAMES:
        return None
    return result.probs[LABEL_NAMES.index(label)]


def caption_text(result: FrameResult) -> str:
    """"P(label)=X%": the model's probability for the label shown (its
    prediction, or your label). Just the label when there's no probability."""
    p = label_probability(result)
    if p is not None:
        return f"P({result.display_label})={p:.0%}"
    return result.display_label or "unlabeled"


def status_tag(result: FrameResult) -> Optional[str]:
    """What Hush has stored for the frame; None if nothing yet."""
    if result.relabeled:
        return TAG_LABELED
    return TAG_SAVED if result.saved else None


def prediction_color(result: FrameResult) -> str:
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
    double_clicked = pyqtSignal(int)       # index
    dragged = pyqtSignal(QPoint)           # the pointer's global position
    released = pyqtSignal()

    def __init__(self, result: FrameResult, idx: int,
                 selected: bool = False, show_status: bool = True, parent=None):
        """`show_status`: show the status tag. Off where every frame is stored anyway."""
        super().__init__(parent)
        self.result = result
        self._show_status = show_status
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
        border_color = prediction_color(result)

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

        layout.addWidget(self._build_caption(result, display_label, border_color))
        return tile

    @staticmethod
    def _build_caption(result: FrameResult, display_label: Optional[str],
                       color: str) -> QFrame:
        """The footer: caption_text(), big enough to read at a glance."""
        text = caption_text(result)
        caption = QFrame()
        caption.setObjectName("caption")
        caption.setFixedHeight(CAPTION_H)
        caption.setStyleSheet(f"QFrame#caption {{ background: {color}; border-radius: 2px; }}")
        row = QHBoxLayout(caption)
        row.setContentsMargins(6, 0, 4, 0)
        text_label = QLabel(text)
        text_label.setObjectName("caption_text")
        text_label.setFont(QFont("Helvetica", CAPTION_FONT_PT, QFont.Weight.Bold))
        text_label.setStyleSheet("color: white; background: transparent;")
        row.addWidget(text_label)
        row.addStretch(1)
        return caption

    def _build_image(self, result: FrameResult) -> QLabel:
        img_label = QLabel()
        img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img_label.setFixedSize(THUMB_SIZE, TILE_IMAGE_H)

        pixmap = thumbnail(result.path, THUMB_SIZE, TILE_IMAGE_H)
        if pixmap.isNull():
            img_label.setText("[missing]")
        else:
            img_label.setPixmap(pixmap)
        self._img_label, self._pixmap = img_label, pixmap
        tag = status_tag(result) if self._show_status else None
        if tag:
            self._add_status_tag(img_label, pixmap, tag)
        return img_label

    @staticmethod
    def _image_rect(img_label: QLabel, pixmap: QPixmap) -> tuple[int, int, int, int]:
        """(left, top, right, bottom) of the image, which is centered in its label."""
        width, height = img_label.width(), img_label.height()
        image_w = pixmap.width() if not pixmap.isNull() else width
        image_h = pixmap.height() if not pixmap.isNull() else height
        left, top = (width - image_w) // 2, (height - image_h) // 2
        return left, top, left + image_w, top + image_h

    @classmethod
    def _add_status_tag(cls, img_label: QLabel, pixmap: QPixmap, tag: str):
        """What Hush has stored, in the image's top-left corner (the selection
        check takes the top-right)."""
        label = QLabel(tag, img_label)
        label.setObjectName("status_tag")
        label.setFont(QFont("Helvetica", TAG_FONT_PT, QFont.Weight.Bold))
        label.setStyleSheet("color: white; background: rgba(0, 0, 0, 0.6); "
                            "border-radius: 4px; padding: 1px 5px;")
        label.adjustSize()
        left, top, _, _ = cls._image_rect(img_label, pixmap)
        label.move(left + SELECTION_BADGE_INSET, top + SELECTION_BADGE_INSET)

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
        _, top, right, _ = FrameThumb._image_rect(img_label, pixmap)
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

    def mouseDoubleClickEvent(self, event):
        # The first click of the pair already arrived as a press, so the
        # frame is selected; this only adds the zoom.
        self.double_clicked.emit(self.idx)


class TileInteraction:
    """Mouse handling shared by every grid of frame tiles.

    Clicks (plain, shift and ⌘) arrive from tiles as presses. A drag arrives as
    mouse moves sent to the pressed tile, which Qt keeps sending to it wherever
    the pointer goes; this maps them to the tile under the pointer and scrolls
    near the grid's edges. While the button is down the owner mustn't rebuild
    its tiles, since that would delete the tile receiving the drag: may_rebuild()
    says so and asks for the rebuild again on release.
    """

    def __init__(self, scroll_area: QScrollArea, on_press: Callable[[int, bool, bool], None],
                 on_drag: Callable[[int], None], rebuild: Callable[[], None],
                 on_double_click: Callable[[int], None]):
        self._scroll_area = scroll_area
        self._on_press = on_press    # (tile index, shift held, ⌘ held)
        self._on_drag = on_drag      # (index of the tile under the pointer)
        self._rebuild = rebuild
        self._on_double_click = on_double_click  # (tile index): zoom
        self.pointer_down = False
        self.rebuild_pending = False

    def attach(self, tile: "FrameThumb"):
        tile.pressed.connect(self.pressed)
        tile.dragged.connect(self.dragged)
        tile.released.connect(self.released)
        tile.double_clicked.connect(self._double_clicked)

    def _double_clicked(self, idx: int):
        self.pointer_down = False  # the zoom view takes over; no drag follows
        self._on_double_click(idx)

    def pressed(self, idx: int, shift: bool, toggle: bool):
        self.pointer_down = True
        self._on_press(idx, shift, toggle)

    def dragged(self, global_pos: QPoint):
        self._autoscroll(global_pos)
        tile = self.tile_at(global_pos)
        if tile is not None:
            self._on_drag(tile.idx)

    def released(self):
        self.pointer_down = False
        if self.rebuild_pending:
            self._rebuild()

    def may_rebuild(self) -> bool:
        """False while a drag needs the tiles; then the rebuild happens on release."""
        if self.pointer_down and not self.left_button_down():
            self.pointer_down = False  # a release we never saw, e.g. after switching apps
        self.rebuild_pending = self.pointer_down
        return not self.pointer_down

    @staticmethod
    def left_button_down() -> bool:
        return bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton)

    def tile_at(self, global_pos: QPoint) -> Optional["FrameThumb"]:
        surface = self._scroll_area.widget()
        widget = surface.childAt(surface.mapFromGlobal(global_pos))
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


def show_selection(tiles: Iterable[QWidget], is_selected: Callable[[FrameResult], bool]):
    """Restyle tiles in place for the current selection (no rebuild, so a drag survives)."""
    for tile in tiles:
        if isinstance(tile, FrameThumb):
            tile.set_selected(is_selected(tile.result))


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

        # The footer: like a tile's, "P(label)=X%" on the prediction's color,
        # and the file name.
        self._footer = QFrame()
        footer_row = QHBoxLayout(self._footer)
        footer_row.setContentsMargins(14, 6, 14, 6)
        self._caption_label = QLabel()
        self._caption_label.setFont(QFont("Helvetica", ZOOM_CAPTION_PT, QFont.Weight.Bold))
        footer_row.addWidget(self._caption_label)
        footer_row.addStretch(1)
        self._name_label = QLabel()
        self._name_label.setFont(QFont("Helvetica", 12))
        footer_row.addWidget(self._name_label)
        layout.addWidget(self._footer)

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

        fname = os.path.basename(item.path)
        caption = caption_text(item)
        self._caption_label.setText(caption)
        self._name_label.setText(fname)
        self._footer.setStyleSheet(
            f"QFrame {{ background: {prediction_color(item)}; }}"
            "QLabel { color: white; background: transparent; }")
        self.setWindowTitle(f"{fname}  {caption}")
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
