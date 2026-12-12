"""Tests for the unified selection manager."""

from hush.selection import SelectionManager


KEYS = ["a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg"]


class TestClick:
    def test_click_selects_just_that_item(self):
        sel = SelectionManager()
        sel.click(0, KEYS)
        sel.click(2, KEYS)
        assert sel.selected == {"c.jpg"}

    def test_clicking_a_selected_item_keeps_it(self):
        sel = SelectionManager()
        sel.click(0, KEYS)
        sel.click(0, KEYS)
        assert sel.selected == {"a.jpg"}

    def test_click_out_of_range_ignored(self):
        sel = SelectionManager()
        sel.click(-1, KEYS)
        sel.click(99, KEYS)
        assert sel.count() == 0


class TestToggleClick:
    def test_cmd_click_adds_and_removes_one_item(self):
        sel = SelectionManager()
        sel.click(0, KEYS)
        sel.click(2, KEYS, toggle=True)
        assert sel.selected == {"a.jpg", "c.jpg"}
        sel.click(0, KEYS, toggle=True)
        assert sel.selected == {"c.jpg"}


class TestShiftClick:
    def test_shift_click_range_forward(self):
        sel = SelectionManager()
        sel.click(1, KEYS)
        sel.click(3, KEYS, shift=True)
        assert sel.selected == {"b.jpg", "c.jpg", "d.jpg"}

    def test_shift_click_range_backward(self):
        sel = SelectionManager()
        sel.click(3, KEYS)
        sel.click(1, KEYS, shift=True)
        assert sel.selected == {"b.jpg", "c.jpg", "d.jpg"}

    def test_shift_click_without_an_anchor_selects_single(self):
        sel = SelectionManager()
        sel.click(2, KEYS, shift=True)
        assert sel.selected == {"c.jpg"}

    def test_shift_click_replaces_the_run_and_keeps_the_anchor(self):
        sel = SelectionManager()
        sel.click(2, KEYS)
        sel.click(4, KEYS, shift=True)
        sel.click(0, KEYS, shift=True)
        assert sel.selected == {"a.jpg", "b.jpg", "c.jpg"}
        assert sel.anchor == "c.jpg"

    def test_cmd_shift_click_adds_a_run(self):
        sel = SelectionManager()
        sel.click(0, KEYS)
        sel.click(2, KEYS, toggle=True)
        sel.click(4, KEYS, shift=True, toggle=True)
        assert sel.selected == {"a.jpg", "c.jpg", "d.jpg", "e.jpg"}

    def test_the_anchor_is_a_key_so_a_shifted_list_still_works(self):
        sel = SelectionManager()
        sel.click(1, KEYS)  # b
        shifted = ["new.jpg"] + KEYS
        sel.click(4, shifted, shift=True)  # d
        assert sel.selected == {"b.jpg", "c.jpg", "d.jpg"}


class TestDrag:
    def test_drag_selects_the_run_from_the_press(self):
        sel = SelectionManager()
        sel.click(1, KEYS)
        sel.drag_to(3, KEYS)
        assert sel.selected == {"b.jpg", "c.jpg", "d.jpg"}
        sel.drag_to(2, KEYS)  # back toward the press: the run shrinks
        assert sel.selected == {"b.jpg", "c.jpg"}

    def test_plain_drag_replaces_the_selection(self):
        sel = SelectionManager()
        sel.click(4, KEYS)
        sel.click(0, KEYS)
        sel.drag_to(1, KEYS)
        assert sel.selected == {"a.jpg", "b.jpg"}

    def test_cmd_drag_adds_a_run(self):
        sel = SelectionManager()
        sel.click(4, KEYS)
        sel.click(0, KEYS, toggle=True)
        sel.drag_to(1, KEYS)
        assert sel.selected == {"a.jpg", "b.jpg", "e.jpg"}

    def test_set_anchor_moves_where_runs_start(self):
        sel = SelectionManager()
        sel.replace(["c.jpg", "d.jpg"])
        sel.set_anchor("d.jpg")
        sel.click(1, KEYS, shift=True)
        assert sel.selected == {"b.jpg", "c.jpg", "d.jpg"}


class TestSelectAll:
    def test_select_all(self):
        sel = SelectionManager()
        sel.select_all(KEYS)
        assert sel.selected == set(KEYS)
        assert sel.count() == 5

    def test_select_all_idempotent(self):
        sel = SelectionManager()
        sel.select_all(KEYS)
        sel.select_all(KEYS)
        assert sel.count() == 5


class TestClear:
    def test_clear(self):
        sel = SelectionManager()
        sel.click(0, KEYS)
        sel.click(1, KEYS, toggle=True)
        sel.clear()
        assert sel.count() == 0
        assert sel.anchor is None

    def test_clear_then_shift_click_is_single(self):
        sel = SelectionManager()
        sel.click(0, KEYS)
        sel.clear()
        sel.click(3, KEYS, shift=True)
        assert sel.selected == {"d.jpg"}


class TestDeselect:
    def test_deselect_removes_key(self):
        sel = SelectionManager()
        sel.click(0, KEYS)
        sel.click(1, KEYS, toggle=True)
        sel.deselect("a.jpg")
        assert not sel.is_selected("a.jpg")
        assert sel.is_selected("b.jpg")
        assert sel.count() == 1

    def test_deselect_not_selected_is_noop(self):
        sel = SelectionManager()
        sel.click(0, KEYS)
        sel.deselect("c.jpg")  # not selected
        assert sel.count() == 1

    def test_deselect_evicted_frame_clears_selection(self):
        """Simulates a live history frame scrolling off — deselect before eviction."""
        sel = SelectionManager()
        sel.click(0, KEYS)
        assert sel.count() == 1
        sel.deselect("a.jpg")  # frame evicted from history
        assert sel.count() == 0


class TestAnchor:
    def test_a_click_sets_the_anchor(self):
        sel = SelectionManager()
        sel.click(2, KEYS)
        assert sel.anchor == "c.jpg"

    def test_clear_forgets_the_anchor(self):
        sel = SelectionManager()
        sel.click(2, KEYS)
        sel.clear()
        assert sel.anchor is None


class TestRetainAndChanges:
    def test_retain_drops_hidden_keys(self):
        sel = SelectionManager()
        sel.select_all(["a", "b", "c"])
        sel.retain(["b", "c", "d"])
        assert sel.selected == {"b", "c"}

    def test_on_change_fires_for_real_changes_only(self):
        calls = []
        sel = SelectionManager(on_change=lambda: calls.append(1))
        sel.clear()                 # nothing selected: no change
        sel.deselect("x")           # not selected: no change
        sel.click(0, ["a", "b"])    # change
        sel.retain(["a", "b"])      # nothing dropped: no change
        sel.retain(["b"])           # change
        sel.clear()                 # nothing left selected: no change
        sel.select_all(["a"])       # change
        sel.clear()                 # change
        assert len(calls) == 4


class TestReplace:
    def test_makes_keys_the_whole_selection(self):
        sel = SelectionManager()
        sel.select_all(["a", "b"])
        sel.replace(["b", "c"])
        assert sel.selected == {"b", "c"}

    def test_reports_only_real_changes(self):
        calls = []
        sel = SelectionManager(on_change=lambda: calls.append(1))
        sel.replace(["a"])
        sel.replace(["a"])
        assert len(calls) == 1
