"""What the Monitor controls bar and the header show, derived from named states.

No Qt here. HushApp captures a MonitorState, and these pure functions say
what every button and notice should be. Because the whole picture comes
from one snapshot, the header and the bar can't disagree, and the tests can
walk every combination of states and check rules such as "every override
offers a way out" (see plans/08desktop_corrections_plan.md, Phase 6).
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from hush.mute_fsm import MUTED_MODES, OVERRIDE_MODES, UNMUTED_OVERRIDES, MuteMode


class Flow(Enum):
    """Where a missed ad is: none open, the ad still playing, or over and awaiting marking."""
    NONE = "none"
    AD_PLAYING = "ad playing"
    AD_OVER = "ad over"


@dataclass(frozen=True)
class MonitorState:
    """Everything the bar and the header depend on, captured at one moment."""
    mute_mode: MuteMode = MuteMode.UNMUTED
    flow: Flow = Flow.NONE
    grid_held: bool = False
    paused: bool = False
    connected: bool = True
    monitoring: bool = True          # a model is loaded
    has_frames: bool = True
    wrong_mute_available: bool = False
    training: bool = False
    override_seconds_left: int = 0
    missed_ad_frames: int = 0


@dataclass(frozen=True)
class ButtonSpec:
    text: str
    tooltip: str
    visible: bool = True
    enabled: bool = True


@dataclass(frozen=True)
class BarSpec:
    flow: ButtonSpec                 # Missed ad → Ad over → Mark as ad
    wrong_mute: ButtonSpec
    cancel_override: ButtonSpec
    escape: ButtonSpec               # Cancel (Esc) or Resume (Esc)
    retrain: ButtonSpec
    notice: Optional[str]            # None: nothing to explain


# ── Text ──────────────────────────────────────────────────────────────────────

MISSED_AD_BUTTON_TEXT = "Missed ad (M)"
AD_OVER_BUTTON_TEXT = "Ad over (M)"
MARK_AS_AD_BUTTON_TEXT = "Mark as ad (A)"
FLOW_BUTTON_TOOLTIPS = {
    MISSED_AD_BUTTON_TEXT: "Mute now and start marking an ad Hush missed",
    AD_OVER_BUTTON_TEXT: "The ad is over: unmute, then check which frames it covered",
    MARK_AS_AD_BUTTON_TEXT: "Label the selected frames as ad",
}
ALREADY_MUTED_TOOLTIP = ("Hush has already muted, so the ad wasn't missed. If it muted late, "
                         "select the early frames and press A.")
WRONG_MUTE_BUTTON_TEXT = "Wrong mute (W)"
WRONG_MUTE_TOOLTIP = "Unmute, and mark the frames behind the last mute as content"
CANCEL_OVERRIDE_BUTTON_TEXT = "Cancel override"
CANCEL_OVERRIDE_TOOLTIP = "Stop waiting for steady content: mute on ad predictions again now"
CANCEL_BUTTON_TEXT = "Cancel (Esc)"
RESUME_BUTTON_TEXT = "Resume (Esc)"
ESCAPE_TOOLTIP = "Same as the Esc key"
RETRAIN_BUTTON_TEXT = "Retrain"
RETRAIN_TOOLTIP = "Train a new model with your corrections and switch to it"

HELD_GRID_TEXT = "Grid held while frames are selected"
MISSED_AD_PLAYING_TEXT = "Missed ad · collecting the ad's frames"
MISSED_AD_OVER_TEXT = ("Missed ad · {n_frames} · click a frame to move the first or"
                       " last frame")
WRONG_MUTE_OVERRIDE_TEXT = ("In OVERRIDE after Wrong mute, normal operation resumes after"
                            " {seconds}s more of steady content")
UNMUTE_OVERRIDE_TEXT = ("In OVERRIDE after an unmute, normal operation resumes after"
                        " {seconds}s more of steady content")
MUTE_OVERRIDE_TEXT = "In OVERRIDE after a manual mute, normal operation resumes when you unmute"

STATUS_NO_MODEL = "NO MODEL"
STATUS_DISCONNECTED = "DISCONNECTED"
STATUS_PAUSED = "PAUSED"
STATUS_OVERRIDE = "OVERRIDE"
STATUS_MUTED = "MUTED"
STATUS_LIVE = "LIVE"


def plural(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


# ── Derivations ───────────────────────────────────────────────────────────────

def header_status(state: MonitorState) -> str:
    """The header's status key, shared with the phone."""
    if not state.monitoring:
        return STATUS_NO_MODEL
    if not state.connected:
        return STATUS_DISCONNECTED
    if state.paused:
        return STATUS_PAUSED
    if state.mute_mode in OVERRIDE_MODES:
        return STATUS_OVERRIDE
    if state.mute_mode == MuteMode.MUTED:
        return STATUS_MUTED
    return STATUS_LIVE


def can_start_missed_ad(state: MonitorState) -> bool:
    """A missed ad needs frames to bracket, and an ad Hush hasn't already muted.

    While Hush has muted, the ad wasn't missed; an ad it caught late is fixed
    by selecting the early frames and pressing A instead.
    """
    return (state.monitoring and state.flow == Flow.NONE and state.has_frames
            and state.mute_mode not in MUTED_MODES)


def bar_spec(state: MonitorState) -> BarSpec:
    in_flow = state.flow != Flow.NONE
    return BarSpec(
        flow=_flow_button(state),
        wrong_mute=ButtonSpec(
            WRONG_MUTE_BUTTON_TEXT, WRONG_MUTE_TOOLTIP, visible=not in_flow,
            enabled=state.monitoring and state.wrong_mute_available),
        cancel_override=ButtonSpec(
            CANCEL_OVERRIDE_BUTTON_TEXT, CANCEL_OVERRIDE_TOOLTIP,
            # During a missed ad, its own notice and Cancel cover the override.
            visible=state.monitoring and not in_flow and state.mute_mode in UNMUTED_OVERRIDES),
        escape=ButtonSpec(
            CANCEL_BUTTON_TEXT if in_flow else RESUME_BUTTON_TEXT, ESCAPE_TOOLTIP,
            visible=in_flow or state.grid_held),
        retrain=ButtonSpec(
            RETRAIN_BUTTON_TEXT, RETRAIN_TOOLTIP,
            enabled=state.monitoring and not in_flow and not state.training),
        notice=_notice(state),
    )


def _flow_button(state: MonitorState) -> ButtonSpec:
    if state.flow == Flow.AD_PLAYING:
        return ButtonSpec(AD_OVER_BUTTON_TEXT, FLOW_BUTTON_TOOLTIPS[AD_OVER_BUTTON_TEXT],
                          enabled=state.monitoring)
    if state.flow == Flow.AD_OVER:
        return ButtonSpec(MARK_AS_AD_BUTTON_TEXT, FLOW_BUTTON_TOOLTIPS[MARK_AS_AD_BUTTON_TEXT],
                          enabled=state.monitoring)
    already_muted = state.monitoring and state.mute_mode in MUTED_MODES
    return ButtonSpec(
        MISSED_AD_BUTTON_TEXT,
        ALREADY_MUTED_TOOLTIP if already_muted else FLOW_BUTTON_TOOLTIPS[MISSED_AD_BUTTON_TEXT],
        enabled=can_start_missed_ad(state))


def _notice(state: MonitorState) -> Optional[str]:
    """Where you are, most specific first: a missed ad, then an override, then a held grid."""
    if state.flow == Flow.AD_PLAYING:
        return MISSED_AD_PLAYING_TEXT
    if state.flow == Flow.AD_OVER:
        return MISSED_AD_OVER_TEXT.format(n_frames=plural(state.missed_ad_frames, "frame"))
    if state.monitoring and state.mute_mode == MuteMode.OVERRIDE_AFTER_MUTE:
        return MUTE_OVERRIDE_TEXT
    if state.monitoring and state.mute_mode == MuteMode.OVERRIDE_AFTER_WRONG_MUTE:
        return WRONG_MUTE_OVERRIDE_TEXT.format(seconds=state.override_seconds_left)
    if state.monitoring and state.mute_mode == MuteMode.OVERRIDE_AFTER_UNMUTE:
        return UNMUTE_OVERRIDE_TEXT.format(seconds=state.override_seconds_left)
    if state.grid_held:
        return HELD_GRID_TEXT
    return None
