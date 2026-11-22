"""Unified selection logic for thumbnail grids.

Handles click, shift-click range, select-all, and clear. Used by both
Live Monitoring and Bulk Capture modes in the desktop app. Pure logic —
no GUI imports. An optional callback reports every change, so the app can
react (e.g. freeze the live grid while anything is selected).
"""

from typing import Callable, Optional


class SelectionManager:
    """Tracks a set of selected item keys (typically file paths).

    The caller provides an ordered list of visible keys (the current page or
    rolling history) so that range selection can compute indices. The manager
    never holds a reference to that list — pass it on each call.
    """

    def __init__(self, on_change: Optional[Callable[[], None]] = None):
        self._selected: set[str] = set()
        self._last_clicked_idx: int | None = None
        self._on_change = on_change

    def _changed(self):
        if self._on_change:
            self._on_change()

    @property
    def selected(self) -> set[str]:
        return self._selected

    @property
    def last_clicked_idx(self) -> int | None:
        return self._last_clicked_idx

    def is_selected(self, key: str) -> bool:
        return key in self._selected

    def click(self, idx: int, visible_keys: list[str], shift: bool = False):
        """Handle a click on item at `idx` within `visible_keys`.

        Plain click toggles the item. Shift-click selects the range from
        the last-clicked item to the current one (inclusive).
        """
        if idx < 0 or idx >= len(visible_keys):
            return

        key = visible_keys[idx]

        if shift and self._last_clicked_idx is not None:
            lo = min(self._last_clicked_idx, idx)
            hi = max(self._last_clicked_idx, idx)
            for i in range(lo, hi + 1):
                if i < len(visible_keys):
                    self._selected.add(visible_keys[i])
        else:
            if key in self._selected:
                self._selected.discard(key)
            else:
                self._selected.add(key)

        self._last_clicked_idx = idx
        self._changed()

    def select_all(self, visible_keys: list[str]):
        """Select every item in the visible set."""
        self._selected.update(visible_keys)
        self._changed()

    def replace(self, keys):
        """Make `keys` the whole selection (e.g. to mirror a missed-ad range)."""
        new = set(keys)
        if new != self._selected:
            self._selected = new
            self._changed()

    def deselect(self, key: str):
        """Remove a single key from the selection (no-op if not selected)."""
        if key in self._selected:
            self._selected.discard(key)
            self._changed()

    def clear(self):
        """Deselect everything and reset last-clicked index."""
        had_selection = bool(self._selected)
        self._selected.clear()
        self._last_clicked_idx = None
        if had_selection:
            self._changed()

    def retain(self, keys):
        """Drop any selected key not in `keys` (e.g. items a filter now hides)."""
        kept = self._selected.intersection(keys)
        if kept != self._selected:
            self._selected = kept
            self._changed()

    def count(self) -> int:
        return len(self._selected)
