"""The Review window: browse, label and clean up the saved training frames.

It works from the database alone, so it never touches the extension and can
be open while the main window monitors a game. It took over Training Data
mode's browsing: filter, search, "Suspicious first", paging, labeling,
delete, undo and zoom.
"""

import logging
import math
import os
from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton,
    QScrollArea, QStatusBar, QVBoxLayout, QWidget,
)

from hush.frame_pipeline import LABEL_NAMES, FrameResult
from hush.grid_widgets import (
    CELL_H, CELL_W, GRID_MARGIN, FrameThumb, TileInteraction, ZoomWindow, show_selection,
)
from hush.label_store import LabelStore
from hush.monitor_bar import plural
from hush.selection import SelectionManager
from hush.train import score_labeled_frames

logger = logging.getLogger(__name__)

FILTER_TO_LABEL = {
    "All": None,
    "Unlabeled": "unlabeled",
    "Ad": "ad",
    "Content": "content",
    "Neither": "neither",
    "Ignore": "ignore",
}
SORT_NEWEST = "Newest first"
SORT_SUSPICIOUS = "Suspicious first"
LABEL_KEYS = {"a": "ad", "c": "content", "n": "neither", "x": "ignore"}
LABELS = ("ad", "content", "neither", "ignore")
REVIEW_LEGEND = (
    "Click, shift-click or drag to select, ⌘-click to add or remove  ·  "
    "A = ad   C = content   N = neither   X = ignore   D = delete  ·  "
    "Z or double-click = zoom   Cmd+A = select all   Esc = deselect  ·  "
    "←/→ = page   Ctrl+Z = undo"
)
SEARCH_W = 220
PAGE_LABEL_MIN_W = 110
GROUP_GAP = 14
_CHEVRON = os.path.join(os.path.dirname(__file__), "assets", "chevron_down.svg")
# One look for the bar's controls: rounded, white, with room for 14 pt text.
# A styled QComboBox loses its native arrow, hence the chevron image.
BAR_STYLE = f"""
QWidget#review_bar {{ background: #d5d8dc; }}
QLabel#bar_label {{ color: #566573; font-size: 13pt; }}
QLabel#page_label {{ color: #2c3e50; font-size: 13pt; }}
QComboBox, QLineEdit {{
    background: white; color: #2c3e50; font-size: 14pt;
    border: 1px solid #aab7b8; border-radius: 6px;
    padding: 4px 10px; min-height: 22px;
}}
QComboBox {{ padding-right: 28px; min-width: 120px; }}
QComboBox:hover, QLineEdit:hover {{ border-color: #2980b9; }}
QComboBox:disabled {{ color: #95a5a6; background: #ecf0f1; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 24px; border: none;
}}
QComboBox::down-arrow {{ image: url("{_CHEVRON}"); width: 12px; height: 8px; }}
QComboBox QAbstractItemView {{
    background: white; color: #2c3e50; font-size: 14pt;
    selection-background-color: #2980b9; selection-color: white;
    border: 1px solid #aab7b8; outline: none;
}}
QPushButton {{
    background: white; color: #2c3e50; font-size: 14pt;
    border: 1px solid #aab7b8; border-radius: 6px; padding: 5px 14px;
}}
QPushButton:hover {{ border-color: #2980b9; }}
QPushButton:disabled {{ color: #aab7b8; background: #ecf0f1; }}
"""
MIN_GRID_W = 600
MIN_GRID_H = 200


class ReviewWindow(QMainWindow):
    """Training frames from the database, a page at a time."""

    def __init__(self, store: LabelStore, db_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hush — Review")
        self.resize(1100, 700)
        self._store = store
        self._db_path = db_path
        self._model_path = ""
        # {screenshot_id: (P(your label), {label: P})}, filled on demand, cleared on model change
        self._score_cache: dict[int, tuple[float, dict[str, float]]] = {}
        self._all_rows: list[dict] = []
        self._rows: list[dict] = []        # filtered and sorted
        self._page = 0
        self._n_scored = 0
        self._undo_stack: list[dict[str, Optional[str]]] = []  # {path: label before}
        self._tiles_shown: list[QWidget] = []
        self._sel = SelectionManager(on_change=self._update_status)
        self._build_ui()

    # ── Building ──────────────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("review_bar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar.setStyleSheet(BAR_STYLE)
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(8)

        self._filter_combo = QComboBox()
        self._filter_combo.addItems(FILTER_TO_LABEL)
        self._filter_combo.currentTextChanged.connect(lambda _: self._apply_filter())
        self._add_labeled(row, "Filter", self._filter_combo)

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Search file names")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setFixedWidth(SEARCH_W)
        self._search_input.textChanged.connect(lambda _: self._apply_filter())
        self._add_labeled(row, "Search", self._search_input)

        self._sort_combo = QComboBox()
        self._sort_combo.addItems([SORT_NEWEST, SORT_SUSPICIOUS])
        self._sort_combo.currentTextChanged.connect(lambda _: self._apply_filter())
        self._add_labeled(row, "Sort", self._sort_combo)

        row.addStretch(1)
        self._btn_prev = QPushButton("\u2039  Prev")
        self._btn_prev.clicked.connect(self._prev_page)
        row.addWidget(self._btn_prev)
        self._page_label = QLabel()
        self._page_label.setObjectName("page_label")
        self._page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_label.setMinimumWidth(PAGE_LABEL_MIN_W)
        row.addWidget(self._page_label)
        self._btn_next = QPushButton("Next  \u203a")
        self._btn_next.clicked.connect(self._next_page)
        row.addWidget(self._btn_next)
        for widget in (self._filter_combo, self._sort_combo, self._search_input,
                       self._btn_prev, self._btn_next):
            widget.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        layout.addWidget(bar)

        self._scroll_area = QScrollArea()
        self._scroll_area.setStyleSheet("QScrollArea { background: #ecf0f1; border: none; }")
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._grid_surface = QWidget()
        self._grid_surface.setStyleSheet("background: #ecf0f1;")
        self._scroll_area.setWidget(self._grid_surface)
        layout.addWidget(self._scroll_area, stretch=1)
        self._tiles = TileInteraction(self._scroll_area, on_press=self._on_press,
                                      on_drag=self._on_drag_to, rebuild=self._render,
                                      on_double_click=lambda _: self._open_zoom())

        legend = QLabel(REVIEW_LEGEND)
        legend.setFont(QFont("Helvetica", 10))
        legend.setStyleSheet("color: #7f8c8d; background: #ecf0f1; padding: 4px 12px;")
        layout.addWidget(legend)

        self._statusbar = QStatusBar()
        self.setStatusBar(self._statusbar)
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self._undo)
        self._set_sort_enabled()

    @staticmethod
    def _add_labeled(row: QHBoxLayout, text: str, widget: QWidget):
        """A quiet label and its control, with a gap before the next group."""
        label = QLabel(text)
        label.setObjectName("bar_label")
        row.addWidget(label)
        row.addWidget(widget)
        row.addSpacing(GROUP_GAP)

    # ── Data ──────────────────────────────────────────────────────────────────

    def set_model_path(self, model_path: str):
        """The active model scores "Suspicious first"; a new one means new scores."""
        if model_path == self._model_path:
            return
        self._model_path = model_path
        self._score_cache = {}
        self._set_sort_enabled()
        if self.isVisible():
            self.reload(keep_selection=True)

    def reload(self, keep_selection: bool = False):
        """Read the frames again, e.g. after the main window saved or labeled some."""
        self._all_rows = self._store.get_all()
        missing = [r["filename"] for r in self._all_rows if not os.path.isfile(r["filename"])]
        if missing:  # files deleted outside Hush: drop their rows
            self._store.delete_screenshots(missing)
            gone = set(missing)
            self._all_rows = [r for r in self._all_rows if r["filename"] not in gone]
        self._apply_filter(keep_selection=keep_selection)

    def _apply_filter(self, keep_selection: bool = False):
        rows = self._all_rows
        wanted = FILTER_TO_LABEL[self._filter_combo.currentText()]
        if wanted == "unlabeled":
            rows = [r for r in rows if r["label"] is None]
        elif wanted is not None:
            rows = [r for r in rows if r["label"] == wanted]
        search = self._search_input.text().strip()
        if search:
            rows = [r for r in rows if search in r["filename"]]

        if self._sort_combo.currentText() == SORT_SUSPICIOUS and self._model_path:
            scores = self._scores()
            rows = sorted(rows, key=lambda r: scores.get(r["id"], (math.inf, None))[0])
            self._n_scored = sum(1 for r in rows if r["id"] in scores)
        else:
            rows = list(reversed(rows))  # newest first
            self._n_scored = 0
        self._rows = rows

        self._page = min(self._page, self._total_pages() - 1)
        if keep_selection:
            # Never keep a frame selected that's no longer on screen: the next
            # keypress would label it unseen.
            self._sel.retain(self._visible_keys())
        else:
            self._sel.clear()
        self._render()
        self._update_status()

    def _scores(self) -> dict[int, tuple[float, dict[str, float]]]:
        if not self._score_cache:
            try:
                self._score_cache = score_labeled_frames(self._db_path, self._model_path)
            except Exception:
                logger.exception("Scoring frames failed; sorting newest first instead")
        return self._score_cache

    def _set_sort_enabled(self):
        enabled = bool(self._model_path)
        self._sort_combo.setEnabled(enabled)
        self._sort_combo.setToolTip("" if enabled else "Load a trained model to sort by score")

    # ── Pages ─────────────────────────────────────────────────────────────────

    def _n_cols(self) -> int:
        width = max(self._scroll_area.viewport().width(), MIN_GRID_W)
        return max(1, (width - GRID_MARGIN * 2) // CELL_W)

    def _page_size(self) -> int:
        height = max(self._scroll_area.viewport().height(), MIN_GRID_H)
        return self._n_cols() * max(1, (height - GRID_MARGIN * 2) // CELL_H)

    def _total_pages(self) -> int:
        return max(1, math.ceil(len(self._rows) / self._page_size()))

    def _page_rows(self) -> list[dict]:
        start = self._page * self._page_size()
        return self._rows[start:start + self._page_size()]

    def _prev_page(self):
        self._go_to_page(self._page - 1)

    def _next_page(self):
        self._go_to_page(self._page + 1)

    def _go_to_page(self, page: int):
        if 0 <= page < self._total_pages() and page != self._page:
            self._page = page
            self._sel.clear()
            self._render()
            self._update_status()

    # ── The grid ──────────────────────────────────────────────────────────────

    def _visible_keys(self) -> list[str]:
        return [r["filename"] for r in self._page_rows()]

    def _visible_items(self) -> list[FrameResult]:
        return [self._row_to_result(r) for r in self._page_rows()]

    def _row_to_result(self, row: dict) -> FrameResult:
        label = row["label"]
        score = self._score_cache.get(row["id"])
        probs = [score[1].get(name, 0.0) for name in LABEL_NAMES] if score else None
        return FrameResult(
            path=row["filename"], captured_at=row.get("captured_at", ""),
            pred_label=label, prob_ad=probs[0] if probs else None, probs=probs,
            uncertain=False, fsm_action=None, relabeled=label is not None, user_label=label,
        )

    def _render(self):
        if not self._tiles.may_rebuild():
            return  # a drag is using the tiles; rebuilt on release
        for widget in self._tiles_shown:
            widget.setParent(None)
            widget.deleteLater()
        self._tiles_shown = []

        items = self._visible_items()
        n_cols = self._n_cols()
        n_rows = max(1, math.ceil(len(items) / n_cols))
        self._grid_surface.setMinimumHeight(GRID_MARGIN * 2 + n_rows * CELL_H)
        if not items:
            empty = QLabel("No frames to show.", self._grid_surface)
            empty.setStyleSheet("color: #7f8c8d;")
            empty.move(GRID_MARGIN, GRID_MARGIN + 60)
            empty.show()
            self._tiles_shown.append(empty)
        for i, result in enumerate(items):
            row, col = divmod(i, n_cols)
            # Every frame here is stored, so the status tag would say nothing.
            tile = FrameThumb(result, idx=i, selected=self._sel.is_selected(result.path),
                              show_status=False, parent=self._grid_surface)
            self._tiles.attach(tile)
            tile.move(GRID_MARGIN + col * CELL_W, GRID_MARGIN + row * CELL_H)
            tile.show()
            self._tiles_shown.append(tile)

        self._page_label.setText(f"Page {self._page + 1} of {self._total_pages()}")
        self._btn_prev.setEnabled(self._page > 0)
        self._btn_next.setEnabled(self._page < self._total_pages() - 1)

    def _on_press(self, idx: int, shift: bool, toggle: bool):
        self._sel.click(idx, self._visible_keys(), shift=shift, toggle=toggle)
        self._show_selection()

    def _on_drag_to(self, idx: int):
        self._sel.drag_to(idx, self._visible_keys())
        self._show_selection()

    def _show_selection(self):
        show_selection(self._tiles_shown, lambda r: self._sel.is_selected(r.path))

    # ── Labeling and deleting ─────────────────────────────────────────────────

    def _relabel_selected(self, label: str):
        paths = sorted(self._sel.selected)
        if not paths:
            return
        before = {r["filename"]: r["label"] for r in self._all_rows if r["filename"] in paths}
        self._set_labels(before, label)
        self._apply_filter(keep_selection=True)

    def _set_labels(self, before: dict[str, Optional[str]], label: str):
        """Label frames, remembering their labels before for undo."""
        self._undo_stack.append(before)
        self._store.set_labels_bulk(list(before), label)
        for row in self._all_rows:
            if row["filename"] in before:
                row["label"] = label

    def _undo(self):
        if not self._undo_stack:
            return
        before = self._undo_stack.pop()
        unlabeled = [path for path, label in before.items() if label is None]
        if unlabeled:
            self._store.clear_labels_bulk(unlabeled)
        for label in LABELS:
            paths = [path for path, old in before.items() if old == label]
            if paths:
                self._store.set_labels_bulk(paths, label)
        self.reload(keep_selection=True)

    def _delete_selected(self):
        self._delete(sorted(self._sel.selected))

    def _delete(self, paths: list[str]):
        """Delete frames from disk and the database. Not undoable."""
        for path in paths:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        self._store.delete_screenshots(paths)
        gone = set(paths)
        self._all_rows = [r for r in self._all_rows if r["filename"] not in gone]
        self._apply_filter()

    # ── Zoom ──────────────────────────────────────────────────────────────────

    def _open_zoom(self):
        """Zoom on the anchor frame, with every frame the filter shows (not just
        this page) to step through with the arrow keys."""
        paths = [r["filename"] for r in self._rows]
        if self._sel.anchor not in paths:
            return
        items = [self._row_to_result(r) for r in self._rows]
        zoom = ZoomWindow(items, paths.index(self._sel.anchor), parent=self)
        zoom.relabeled.connect(lambda idx, label: self._on_zoom_relabel(items, idx, label))
        zoom.deleted.connect(lambda idx: self._on_zoom_delete(items, idx))
        zoom.navigated.connect(self._on_zoom_navigate)
        zoom.undo_requested.connect(self._undo)
        zoom.exec()

    def _on_zoom_navigate(self, result: FrameResult):
        """Keep the grid on the frame the zoom view shows: its page, selected."""
        paths = [r["filename"] for r in self._rows]
        self._sel.clear()
        if result.path in paths:
            self._page = paths.index(result.path) // self._page_size()
            keys = self._visible_keys()
            self._sel.click(keys.index(result.path), keys)
        self._render()
        self._update_status()

    def _on_zoom_relabel(self, items: list[FrameResult], idx: int, label: str):
        if 0 <= idx < len(items):
            path = items[idx].path
            old = next((r["label"] for r in self._all_rows if r["filename"] == path), None)
            self._set_labels({path: old}, label)
            self._apply_filter(keep_selection=True)

    def _on_zoom_delete(self, items: list[FrameResult], idx: int):
        if 0 <= idx < len(items):
            self._delete([items.pop(idx).path])

    # ── Keys and window events ────────────────────────────────────────────────

    def keyPressEvent(self, event):
        if isinstance(QApplication.focusWidget(), QLineEdit):
            super().keyPressEvent(event)
            return
        key = event.text().lower()
        if key in LABEL_KEYS:
            self._relabel_selected(LABEL_KEYS[key])
        elif key == "d" and self._sel.count():
            self._delete_selected()
        elif key == "z":
            self._open_zoom()
        elif event.key() == Qt.Key.Key_Escape:
            self._sel.clear()
            self._show_selection()
        elif event.key() == Qt.Key.Key_Left:
            self._prev_page()
        elif event.key() == Qt.Key.Key_Right:
            self._next_page()
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier
              and event.key() == Qt.Key.Key_A):
            self._sel.select_all(self._visible_keys())
            self._show_selection()
        else:
            super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._page = min(self._page, self._total_pages() - 1)
        self._render()

    def showEvent(self, event):
        super().showEvent(event)
        self.reload(keep_selection=True)

    # ── Status ────────────────────────────────────────────────────────────────

    def _update_status(self):
        rows = self._all_rows
        counts = {label: sum(1 for r in rows if r["label"] == label) for label in ("ad", "content")}
        unlabeled = sum(1 for r in rows if r["label"] is None)
        parts = [plural(len(rows), "frame"), f"{unlabeled} unlabeled",
                 f"{counts['ad']} ad", f"{counts['content']} content",
                 f"showing {len(self._rows)}"]
        if self._sel.count():
            parts.append(f"{self._sel.count()} selected")
        if self._n_scored:
            unscored = len(self._rows) - self._n_scored
            parts.append(f"{self._n_scored} scored" + (
                f", {unscored} unscored (retrain to include)" if unscored else ""))
        self._statusbar.showMessage("  ·  ".join(parts))
