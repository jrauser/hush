"""Report unexpected errors loudly, and keep running.

Under PyQt6 an exception that escapes a slot (anything Qt calls: a button, a
timer, a frame arriving) aborts the whole process. That would quit Hush
mid-game, perhaps with the tab muted, and the only trace would be a log
nobody reads. Instead, the error is logged and shown in a dialog with the
traceback, and Hush carries on.

One dialog at a time: an error that repeats on every frame would otherwise
open a new dialog every couple of seconds, so repeats while it's open only
update a count in it.
"""

import logging
import sys
import traceback
from types import TracebackType
from typing import Optional

from PyQt6.QtWidgets import QMessageBox, QWidget

logger = logging.getLogger(__name__)

TITLE = "Hush hit an error"
INTRO = ("Something went wrong inside Hush. It's still running, but this is a "
         "bug: please copy the details (Show Details) and report it.")


class ErrorReporter:
    def __init__(self, parent: Optional[QWidget] = None):
        self._parent = parent
        self._dialog: Optional[QMessageBox] = None
        self._first: str = ""
        self.repeats = 0  # errors since the dialog opened, after the first

    def install(self):
        """Handle every uncaught exception from now on (Qt slots included)."""
        sys.excepthook = self.report

    def report(self, exc_type: type[BaseException], exc: BaseException,
               tb: Optional[TracebackType]):
        if issubclass(exc_type, KeyboardInterrupt):  # Ctrl+C still quits
            sys.__excepthook__(exc_type, exc, tb)
            return
        logger.error("Unexpected error", exc_info=(exc_type, exc, tb))
        if self._dialog is not None and self._dialog.isVisible():
            self.repeats += 1
            self._dialog.setInformativeText(self._summary())
            return
        self._first = f"{exc_type.__name__}: {exc}"
        self.repeats = 0
        # macOS doesn't show a message box's window title, so the headline is its text.
        self._dialog = QMessageBox(QMessageBox.Icon.Critical, TITLE, TITLE,
                                   QMessageBox.StandardButton.Ok, self._parent)
        self._dialog.setInformativeText(self._summary())
        self._dialog.setDetailedText("".join(traceback.format_exception(exc_type, exc, tb)))
        self._dialog.setModal(False)  # monitoring carries on behind it
        self._dialog.show()

    @property
    def dialog(self) -> Optional[QMessageBox]:
        return self._dialog

    def _summary(self) -> str:
        more = f"\n\n…and {self.repeats} more since." if self.repeats else ""
        return f"{INTRO}\n\n{self._first}{more}"
