"""Tests for ErrorReporter: errors are shown and logged, and Hush keeps running."""

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from hush.error_report import TITLE, ErrorReporter  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def reporter(qapp, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # restored after the test
    errors = ErrorReporter()
    errors.install()
    yield errors
    if errors.dialog is not None:
        errors.dialog.close()


def _raise(exc):
    try:
        raise exc
    except BaseException:
        return sys.exc_info()


def test_an_error_is_shown_with_its_traceback(reporter):
    reporter.report(*_raise(ValueError("bad frame")))
    dialog = reporter.dialog
    assert dialog.isVisible() and dialog.text() == TITLE
    assert "ValueError: bad frame" in dialog.informativeText()
    assert "Traceback" in dialog.detailedText()
    assert not dialog.isModal()  # monitoring carries on behind it


def test_an_error_is_logged(reporter, caplog):
    with caplog.at_level("ERROR"):
        reporter.report(*_raise(RuntimeError("boom")))
    assert "Unexpected error" in caplog.text and "boom" in caplog.text


def test_repeats_update_one_dialog(reporter):
    reporter.report(*_raise(ValueError("first")))
    first = reporter.dialog
    reporter.report(*_raise(ValueError("second")))
    reporter.report(*_raise(ValueError("third")))
    assert reporter.dialog is first
    assert "ValueError: first" in first.informativeText()
    assert "2 more since" in first.informativeText()


def test_a_new_dialog_after_the_last_was_closed(reporter):
    reporter.report(*_raise(ValueError("first")))
    reporter.dialog.close()
    reporter.report(*_raise(ValueError("again")))
    assert "again" in reporter.dialog.informativeText()
    assert reporter.repeats == 0


def test_an_error_in_a_qt_slot_no_longer_aborts(reporter, qapp):
    """The case that motivated this: PyQt6 would abort the process here."""
    def broken():
        raise ZeroDivisionError("in a slot")
    QTimer.singleShot(0, broken)
    qapp.processEvents()
    assert "ZeroDivisionError" in reporter.dialog.informativeText()


def test_ctrl_c_still_goes_to_python(reporter, monkeypatch):
    seen = []
    monkeypatch.setattr(sys, "__excepthook__", lambda *a: seen.append(a[0]))
    reporter.report(*_raise(KeyboardInterrupt()))
    assert seen == [KeyboardInterrupt] and reporter.dialog is None
