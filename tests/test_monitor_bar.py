"""Tests for monitor_bar.py.

Rather than a handful of examples, most tests here walk every combination of
the named states and check a rule that must always hold. The bug that
prompted this (an override after Ad over with nothing in the bar and no way
out) broke the "every override has a way out" rule.
"""

import itertools

import pytest

from hush.monitor_bar import (
    AUTO_MUTE_OFF_TEXT, NO_MODEL_CAPTURING_TEXT, NO_MODEL_TEXT, STATUS_AUTO_MUTE_OFF,
    STATUS_CAPTURING, STATUS_DISCONNECTED, STATUS_NO_MODEL,
    AD_OVER_BUTTON_TEXT, CANCEL_BUTTON_TEXT, MARK_AS_AD_BUTTON_TEXT, MISSED_AD_BUTTON_TEXT,
    MUTE_OVERRIDE_TEXT, RESUME_BUTTON_TEXT, STATUS_LIVE, STATUS_MUTED, STATUS_OVERRIDE, Flow,
    MonitorState, bar_spec, can_start_missed_ad, header_status, plural,
)
from hush.mute_fsm import MUTED_MODES, OVERRIDE_MODES, UNMUTED_OVERRIDES, MuteMode

BOOLEAN_FIELDS = ("grid_held", "auto_mute", "bulk_capture", "connected", "monitoring", "has_frames",
                  "wrong_mute_available", "training")


def _every_state():
    """Every combination of mute mode, missed-ad step and the yes/no facts."""
    for mode, flow, *flags in itertools.product(
            MuteMode, Flow, *([False, True] for _ in BOOLEAN_FIELDS)):
        yield MonitorState(mute_mode=mode, flow=flow, override_seconds_left=12,
                           missed_ad_frames=7, **dict(zip(BOOLEAN_FIELDS, flags)))


STATES = list(_every_state())


def test_walks_every_combination():
    assert len(STATES) == len(MuteMode) * len(Flow) * 2 ** len(BOOLEAN_FIELDS)


@pytest.fixture
def each():
    """Run a rule over every state, naming the first state that breaks it."""
    def run(rule):
        for state in STATES:
            try:
                rule(state)
            except AssertionError as error:
                raise AssertionError(f"{state}: {error}") from error
    return run


class TestRulesForEveryState:
    def test_anything_unusual_is_explained(self, each):
        def rule(state):
            spec = bar_spec(state)
            unusual = (state.flow != Flow.NONE or state.grid_held or not state.monitoring
                       or not state.auto_mute
                       or (state.monitoring and state.mute_mode in OVERRIDE_MODES))
            assert (spec.notice is not None) == unusual
        each(rule)

    def test_every_override_has_a_way_out_or_says_how_it_ends(self, each):
        def rule(state):
            if not (state.monitoring and state.flow == Flow.NONE
                    and state.mute_mode in OVERRIDE_MODES):
                return
            spec = bar_spec(state)
            if state.mute_mode in UNMUTED_OVERRIDES:
                assert spec.cancel_override.visible and spec.cancel_override.enabled
                assert f"{state.override_seconds_left}s" in spec.notice
            else:
                assert spec.notice == MUTE_OVERRIDE_TEXT  # ends when you unmute
        each(rule)

    def test_cancel_override_only_for_an_unmuted_override_outside_a_missed_ad(self, each):
        def rule(state):
            expected = (state.monitoring and state.flow == Flow.NONE
                        and state.mute_mode in UNMUTED_OVERRIDES)
            assert bar_spec(state).cancel_override.visible == expected
        each(rule)

    def test_header_says_override_exactly_in_an_override(self, each):
        def rule(state):
            if state.monitoring and state.connected and state.auto_mute:
                assert (header_status(state) == STATUS_OVERRIDE) == (state.mute_mode in OVERRIDE_MODES)
        each(rule)

    def test_esc_button_shows_when_there_is_something_to_escape(self, each):
        def rule(state):
            escape = bar_spec(state).escape
            assert escape.visible == (state.flow != Flow.NONE or state.grid_held)
            if escape.visible:
                assert escape.text == (CANCEL_BUTTON_TEXT if state.flow != Flow.NONE
                                       else RESUME_BUTTON_TEXT)
        each(rule)

    def test_the_first_button_names_the_next_step(self, each):
        def rule(state):
            expected = {Flow.NONE: MISSED_AD_BUTTON_TEXT, Flow.AD_PLAYING: AD_OVER_BUTTON_TEXT,
                        Flow.AD_OVER: MARK_AS_AD_BUTTON_TEXT}[state.flow]
            assert bar_spec(state).flow.text == expected
        each(rule)

    def test_wrong_mute_is_hidden_during_a_missed_ad_and_enabled_only_when_available(self, each):
        def rule(state):
            wrong_mute = bar_spec(state).wrong_mute
            assert wrong_mute.visible == (state.flow == Flow.NONE)
            assert wrong_mute.enabled == (
                state.monitoring and state.auto_mute and state.wrong_mute_available)
        each(rule)

    def test_retrain_waits_for_a_missed_ad_or_training_to_finish(self, each):
        def rule(state):
            assert bar_spec(state).retrain.enabled == (
                state.monitoring and state.flow == Flow.NONE and not state.training)
        each(rule)

    def test_nothing_is_enabled_without_a_model(self, each):
        def rule(state):
            if state.monitoring:
                return
            spec = bar_spec(state)
            for button in (spec.flow, spec.wrong_mute, spec.retrain):
                assert not button.enabled
            assert not spec.cancel_override.visible
        each(rule)

    def test_a_missed_ad_never_starts_while_muted_or_with_auto_mute_off(self, each):
        def rule(state):
            if state.mute_mode in MUTED_MODES or not state.auto_mute:
                assert not can_start_missed_ad(state)
            if state.flow == Flow.NONE:
                assert bar_spec(state).flow.enabled == can_start_missed_ad(state)
        each(rule)

    def test_every_visible_button_has_text_and_a_tooltip(self, each):
        def rule(state):
            spec = bar_spec(state)
            for button in (spec.flow, spec.wrong_mute, spec.cancel_override, spec.escape,
                           spec.retrain):
                if button.visible:
                    assert button.text and button.tooltip
        each(rule)


class TestExamples:
    def test_plain_monitoring_shows_no_notice(self):
        spec = bar_spec(MonitorState())
        assert spec.notice is None
        assert header_status(MonitorState()) == STATUS_LIVE

    def test_muted_header(self):
        assert header_status(MonitorState(mute_mode=MuteMode.MUTED)) == STATUS_MUTED

    def test_missed_ad_over_counts_frames(self):
        spec = bar_spec(MonitorState(flow=Flow.AD_OVER, missed_ad_frames=1))
        assert "1 frame " in spec.notice

    def test_plural(self):
        assert plural(1, "frame") == "1 frame"
        assert plural(2, "frame") == "2 frames"


class TestSwitches:
    def test_header_without_a_model(self):
        assert header_status(MonitorState(monitoring=False)) == STATUS_NO_MODEL
        assert header_status(MonitorState(monitoring=False, bulk_capture=True)) == STATUS_CAPTURING

    def test_header_with_auto_mute_off(self):
        assert header_status(MonitorState(auto_mute=False)) == STATUS_AUTO_MUTE_OFF

    def test_waiting_for_the_extension_comes_first(self):
        state = MonitorState(monitoring=False, bulk_capture=True, connected=False)
        assert header_status(state) == STATUS_DISCONNECTED

    def test_notices(self):
        assert bar_spec(MonitorState(monitoring=False, bulk_capture=True)).notice == (
            NO_MODEL_CAPTURING_TEXT)
        assert bar_spec(MonitorState(monitoring=False)).notice == NO_MODEL_TEXT
        assert bar_spec(MonitorState(auto_mute=False)).notice == AUTO_MUTE_OFF_TEXT

