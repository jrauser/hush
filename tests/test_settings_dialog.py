"""Tests for the Settings dialog's phone-remote controls (offscreen Qt)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from hush.settings_dialog import (  # noqa: E402
    DEFAULT_REMOTE_PORT, KEY_REMOTE_ENABLED, KEY_REMOTE_PORT, SettingsDialog,
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _dialog(**current):
    return SettingsDialog(db_path=":memory:", current=current, models_dir="models")


def test_port_greyed_out_when_remote_off(qapp):
    dialog = _dialog()
    assert not dialog._remote_check.isChecked()
    assert not dialog._remote_spin.isEnabled()
    assert dialog._remote_spin.value() == DEFAULT_REMOTE_PORT


def test_port_editable_when_remote_on(qapp):
    dialog = _dialog(**{KEY_REMOTE_ENABLED: "True", KEY_REMOTE_PORT: "6000"})
    assert dialog._remote_check.isChecked()
    assert dialog._remote_spin.isEnabled()
    assert dialog._remote_spin.value() == 6000


def test_toggling_checkbox_toggles_port(qapp):
    dialog = _dialog()
    dialog._remote_check.setChecked(True)
    assert dialog._remote_spin.isEnabled()
    dialog._remote_check.setChecked(False)
    assert not dialog._remote_spin.isEnabled()
