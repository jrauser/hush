"""An on/off switch, like the ones in macOS System Settings.

Qt has no switch widget, so this one is drawn: a rounded track, blue with the
knob on the right when on, gray with the knob on the left when off. It can
follow a checkable QAction, so a switch and a menu item stay the same.
"""

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QAction, QColor, QPainter
from PyQt6.QtWidgets import QAbstractButton, QWidget

TRACK_W = 40
TRACK_H = 22
KNOB_MARGIN = 2
ON_COLOR = QColor("#2980b9")
OFF_COLOR = QColor("#566573")
DISABLED_COLOR = QColor("#34495e")
KNOB_COLOR = QColor("#ffffff")
DISABLED_KNOB_COLOR = QColor("#7f8c8d")


class ToggleSwitch(QAbstractButton):
    def __init__(self, parent: QWidget = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keys stay with the grid

    def sizeHint(self) -> QSize:
        return QSize(TRACK_W, TRACK_H)

    def follow(self, action: QAction):
        """Show the action's state, and flip it when clicked."""
        self.clicked.connect(action.trigger)
        action.changed.connect(lambda: self._show(action))
        self.setToolTip(action.toolTip())
        self._show(action)

    def _show(self, action: QAction):
        self.setChecked(action.isChecked())
        self.setEnabled(action.isEnabled())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if not self.isEnabled():
            track, knob = DISABLED_COLOR, DISABLED_KNOB_COLOR
        else:
            track, knob = (ON_COLOR if self.isChecked() else OFF_COLOR), KNOB_COLOR
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(0, 0, TRACK_W, TRACK_H), TRACK_H / 2, TRACK_H / 2)
        diameter = TRACK_H - 2 * KNOB_MARGIN
        x = TRACK_W - KNOB_MARGIN - diameter if self.isChecked() else KNOB_MARGIN
        painter.setBrush(knob)
        painter.drawEllipse(QRectF(x, KNOB_MARGIN, diameter, diameter))
