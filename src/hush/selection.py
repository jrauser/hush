"""Unified selection logic for thumbnail grids.

The standard Mac rules: a click selects just that item, shift-click selects
the run from the anchor to it, ⌘-click adds or removes one item, and
dragging selects the run from where the press started to where the pointer
is, like selecting text. Used by both the live grid and Training Data. Pure
logic, no GUI imports. An optional callback reports every change, so the app
can react (e.g. freeze the live grid while anything is selected).
"""

from typing import Callable, Optional


class SelectionManager:
    """Tracks a set of selected item keys (frame ids or file paths).

    The caller provides the ordered list of visible keys on each call, so
    runs can be computed; the manager never holds on to it. The anchor (the
    item a shift-click or drag runs from) is kept as a key, so it stays put
    if the visible list shifts.
    """

    def __init__(self, on_change: Optional[Callable[[], None]] = None):
        self._selected: set[str] = set()
        self._anchor: Optional[str] = None
        self._drag_base: set[str] = set()  # what a drag adds its run to
        self._on_change = on_change

    def _changed(self):
        if self._on_change:
            self._on_change()

    def _set(self, keys: set[str]):
        if keys != self._selected:
            self._selected = keys
            self._changed()

    @property
    def selected(self) -> set[str]:
        return self._selected

    @property
    def anchor(self) -> Optional[str]:
        return self._anchor

    def is_selected(self, key: str) -> bool:
        return key in self._selected

    def click(self, idx: int, visible_keys: list[str], shift: bool = False,
              toggle: bool = False):
        """A press on the item at `idx`: the start of a click or a drag.

        Plain: select just this item. Shift: select the run from the anchor
        (plus, with toggle, what was already selected). Toggle (⌘): add or
        remove this item. A drag that follows (drag_to) runs from here.
        """
        if idx < 0 or idx >= len(visible_keys):
            return
        key = visible_keys[idx]
        if shift and self._anchor in visible_keys:
            self._drag_base = set(self._selected) if toggle else set()
            self.drag_to(idx, visible_keys)
            return
        if toggle:
            self._drag_base = self._selected - {key}
            self._anchor = key
            self._set(self._selected ^ {key})
        else:
            self._drag_base = set()
            self._anchor = key
            self._set({key})

    def drag_to(self, idx: int, visible_keys: list[str]):
        """While dragging: select the run from the anchor to the item at `idx`."""
        if idx < 0 or idx >= len(visible_keys) or self._anchor not in visible_keys:
            return
        start = visible_keys.index(self._anchor)
        lo, hi = min(start, idx), max(start, idx)
        self._set(self._drag_base | set(visible_keys[lo:hi + 1]))

    def set_anchor(self, key: Optional[str]):
        """Where the next shift-click or drag runs from."""
        self._anchor = key

    def select_all(self, visible_keys: list[str]):
        """Select every item in the visible set."""
        self._set(self._selected | set(visible_keys))

    def replace(self, keys):
        """Make `keys` the whole selection (e.g. to mirror a missed-ad range)."""
        self._set(set(keys))

    def deselect(self, key: str):
        """Remove a single key from the selection (no-op if not selected)."""
        if key in self._selected:
            self._set(self._selected - {key})

    def clear(self):
        """Deselect everything and forget the anchor."""
        self._anchor = None
        self._drag_base = set()
        self._set(set())

    def retain(self, keys):
        """Drop any selected key not in `keys` (e.g. items a filter now hides)."""
        self._set(self._selected.intersection(keys))

    def count(self) -> int:
        return len(self._selected)
