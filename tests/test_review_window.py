"""Tests for the Review window: browsing, labeling and cleaning up saved frames."""

import os
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QKeyEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

from hush.label_store import LabelStore  # noqa: E402
from hush.review_window import SORT_SUSPICIOUS, ReviewWindow  # noqa: E402
from tests.fakes import make_jpeg_bytes  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def make_review(qapp, tmp_path):
    windows = []

    def make(n_frames=3, labels=()):
        store = LabelStore(":memory:")
        for i in range(n_frames):
            path = tmp_path / f"f{i:03d}.jpg"
            path.write_bytes(make_jpeg_bytes())
            store.add_screenshot(str(path), f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}")
        for i, label in enumerate(labels):
            if label:
                store.set_label(str(tmp_path / f"f{i:03d}.jpg"), label)
        review = ReviewWindow(store, ":memory:")
        review.resize(1100, 700)
        review.reload()
        windows.append(review)
        return review

    yield make
    for review in windows:
        review.close()


def _press(window, key, text=""):
    window.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text))


def _labels(review):
    return {os.path.basename(r["filename"]): r["label"] for r in review._store.get_all()}


class TestBrowsing:
    def test_shows_newest_first(self, make_review):
        review = make_review(3)
        assert [os.path.basename(k) for k in review._visible_keys()] == [
            "f002.jpg", "f001.jpg", "f000.jpg"]

    def test_filters_by_label(self, make_review):
        review = make_review(3, labels=("ad", None, "content"))
        review._filter_combo.setCurrentText("Unlabeled")
        assert [os.path.basename(k) for k in review._visible_keys()] == ["f001.jpg"]
        review._filter_combo.setCurrentText("Ad")
        assert [os.path.basename(k) for k in review._visible_keys()] == ["f000.jpg"]

    def test_search_filters_as_you_type_and_clears(self, make_review):
        review = make_review(3)
        review._search_input.setText("f001")
        assert len(review._visible_keys()) == 1
        review._search_input.clear()  # what the field's clear button does
        assert len(review._visible_keys()) == 3

    def test_page_indicator(self, make_review):
        review = make_review(300)
        assert review._page_label.text() == f"Page 1 of {review._total_pages()}"

    def test_pages(self, make_review):
        review = make_review(300)
        per_page = review._page_size()
        assert len(review._visible_keys()) == per_page
        _press(review, Qt.Key.Key_Right)
        assert review._page == 1
        _press(review, Qt.Key.Key_Left)
        assert review._page == 0

    def test_drops_rows_whose_files_are_gone(self, make_review, tmp_path):
        review = make_review(3)
        os.remove(tmp_path / "f001.jpg")
        review.reload()
        assert len(review._visible_keys()) == 2
        assert len(review._store.get_all()) == 2


class TestLabeling:
    def test_keys_label_the_selection(self, make_review):
        review = make_review(3)
        review._on_press(0, False, False)
        _press(review, Qt.Key.Key_A, "a")
        assert _labels(review)["f002.jpg"] == "ad"

    def test_relabel_drops_frames_the_filter_hides(self, make_review):
        review = make_review(3)
        review._filter_combo.setCurrentText("Unlabeled")
        review._on_press(0, False, False)
        review._on_press(1, False, True)
        assert review._sel.count() == 2
        review._relabel_selected("ad")
        assert review._sel.count() == 0  # both relabeled frames left the view
        assert len(review._visible_keys()) == 1

    def test_relabel_keeps_frames_still_shown(self, make_review):
        review = make_review(3)
        review._on_press(0, False, False)
        review._relabel_selected("ad")
        assert review._sel.count() == 1

    def test_undo_restores_the_labels_before(self, make_review):
        review = make_review(3, labels=("content", None, None))
        review._on_press(0, False, False)
        review._on_press(2, True, False)  # all three
        review._relabel_selected("ad")
        review._undo()
        assert _labels(review) == {"f000.jpg": "content", "f001.jpg": None, "f002.jpg": None}

    def test_delete_removes_file_and_row(self, make_review, tmp_path):
        review = make_review(3)
        review._on_press(0, False, False)
        _press(review, Qt.Key.Key_D, "d")
        assert not (tmp_path / "f002.jpg").exists()
        assert "f002.jpg" not in _labels(review)

    def test_drag_selects_a_run(self, make_review):
        review = make_review(5)
        review._on_press(1, False, False)
        review._on_drag_to(3)
        assert review._sel.selected == set(review._visible_keys()[1:4])

    def test_tiles_show_the_selection_in_place(self, make_review):
        review = make_review(3)
        tile = review._tiles_shown[1]
        review._on_press(1, False, False)
        assert tile in review._tiles_shown and tile.selected


class TestSuspiciousFirst:
    def test_needs_a_model(self, make_review):
        review = make_review(3)
        assert not review._sort_combo.isEnabled()
        review.set_model_path("models/x.joblib")
        assert review._sort_combo.isEnabled()

    def test_sorts_by_disagreement(self, make_review):
        review = make_review(3, labels=("ad", "ad", "ad"))
        ids = {os.path.basename(r["filename"]): r["id"] for r in review._store.get_all()}
        def score(p_ad):
            return (p_ad, {"ad": p_ad, "content": 1 - p_ad, "neither": 0.0})
        scores = {ids["f000.jpg"]: score(0.9), ids["f001.jpg"]: score(0.1),
                  ids["f002.jpg"]: score(0.5)}
        review.set_model_path("models/x.joblib")
        with patch("hush.review_window.score_labeled_frames", return_value=scores):
            review._sort_combo.setCurrentText(SORT_SUSPICIOUS)
        assert [os.path.basename(k) for k in review._visible_keys()] == [
            "f001.jpg", "f002.jpg", "f000.jpg"]
        captions = [t.findChild(QLabel, "caption_text").text() for t in review._tiles_shown]
        assert captions == ["P(ad)=10%", "P(ad)=50%", "P(ad)=90%"]

    def test_a_new_model_clears_the_scores(self, make_review):
        review = make_review(1)
        review._score_cache = {1: (0.5, 0.5)}
        review.set_model_path("models/y.joblib")
        assert review._score_cache == {}


class TestKeepsCurrent:
    def test_reload_keeps_the_selection(self, make_review):
        review = make_review(3)
        review._on_press(0, False, False)
        selected = set(review._sel.selected)
        review.reload(keep_selection=True)
        assert review._sel.selected == selected

    def test_tiles_have_no_status_tag(self, make_review):
        review = make_review(2, labels=("ad", None))
        assert all(t.findChild(QLabel, "status_tag") is None for t in review._tiles_shown)


class TestZoom:
    def test_double_click_opens_zoom_on_that_frame(self, make_review):
        review = make_review(3)
        tile = review._tiles_shown[1]
        with patch("hush.review_window.ZoomWindow") as zoom:
            tile.pressed.emit(1, False, False)   # the first click of the pair
            tile.double_clicked.emit(1)
        zoom.assert_called_once()
        items, start = zoom.call_args.args[:2]
        assert items[start].path == review._visible_keys()[1]
        assert review._sel.selected == {review._visible_keys()[1]}

    def test_zoom_footer_shows_the_probability(self, make_review):
        from hush.grid_widgets import ZoomWindow
        review = make_review(1, labels=("ad",))
        row = review._store.get_all()[0]
        review._score_cache = {row["id"]: (0.12, {"ad": 0.12, "content": 0.8, "neither": 0.08})}
        zoom = ZoomWindow(review._visible_items(), 0)
        assert zoom._caption_label.text() == "P(ad)=12%"
        assert zoom._name_label.text() == "f000.jpg"
        zoom.close()

    def test_zoom_steps_through_every_page(self, make_review):
        review = make_review(300)
        per_page = review._page_size()
        last_on_page = review._visible_keys()[-1]
        review._on_press(per_page - 1, False, False)  # the page's last frame
        with patch("hush.review_window.ZoomWindow") as zoom:
            review._open_zoom()
        items, start = zoom.call_args.args[:2]
        assert len(items) == 300
        assert items[start].path == last_on_page
        assert items[start + 1].path == review._rows[per_page]["filename"]

    def test_the_grid_follows_the_zoom_to_another_page(self, make_review):
        review = make_review(300)
        per_page = review._page_size()
        next_page_first = review._row_to_result(review._rows[per_page])
        review._on_zoom_navigate(next_page_first)
        assert review._page == 1
        assert review._sel.selected == {next_page_first.path}

