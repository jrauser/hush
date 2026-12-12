"""Streak-based mute state machine.

Pure logic — no I/O, no GUI, no subprocess. Call update() with each
new predicted label. The FSM returns what to do ('mute', 'unmute', or None);
the caller decides how to act on it.

The state is one MuteMode. Pausing is separate: it freezes whatever the
mode is until resumed.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class MuteMode(Enum):
    UNMUTED = "unmuted"                      # following predictions, sound on
    MUTED = "muted"                          # following predictions, sound off
    OVERRIDE_AFTER_UNMUTE = "override after unmute"          # until a content run
    OVERRIDE_AFTER_WRONG_MUTE = "override after wrong mute"  # until a longer one
    OVERRIDE_AFTER_MUTE = "override after mute"              # until the user unmutes


UNMUTED_OVERRIDES = (MuteMode.OVERRIDE_AFTER_UNMUTE, MuteMode.OVERRIDE_AFTER_WRONG_MUTE)
MUTED_MODES = (MuteMode.MUTED, MuteMode.OVERRIDE_AFTER_MUTE)
OVERRIDE_MODES = UNMUTED_OVERRIDES + (MuteMode.OVERRIDE_AFTER_MUTE,)


@dataclass
class HoldStats:
    """What happened during an override after a Wrong mute, for the log."""
    content_run: int               # content frames in a row needed to end it
    frames: int = 0
    longest_content_run: int = 0
    longest_ad_run: int = 0        # ad predictions it ignored, in a row
    ended_by: Optional[str] = None  # HOLD_ENDED_BY_* once it's over


HOLD_ENDED_BY_CONTENT = "steady content"
HOLD_ENDED_BY_MANUAL_MUTE = "a manual mute"
HOLD_ENDED_BY_USER = "the user"
HOLD_ENDED_BY_AUTO_MUTE_OFF = "turning Auto mute off"


class MuteFSM:
    def __init__(self, mute_delay=2, unmute_delay=3):
        self.mute_delay = mute_delay
        self.unmute_delay = unmute_delay
        self.mode = MuteMode.UNMUTED
        self.ad_streak = 0
        self.ok_streak = 0
        self.paused = False
        # Content frames in a row that end the current unmuted override.
        self._override_content_run = unmute_delay
        # Present exactly while mode is OVERRIDE_AFTER_WRONG_MUTE.
        self.hold: Optional[HoldStats] = None

    # ── Derived views of the mode ─────────────────────────────────────────────

    @property
    def muted(self) -> bool:
        return self.mode in MUTED_MODES

    @property
    def override(self) -> bool:
        return self.mode in OVERRIDE_MODES

    @property
    def override_is_muted(self) -> bool:
        """In an override that holds the tab muted until the user unmutes it."""
        return self.mode == MuteMode.OVERRIDE_AFTER_MUTE

    def override_frames_remaining(self) -> int:
        """Content frames still needed to end an unmuted override (else 0)."""
        if self.mode not in UNMUTED_OVERRIDES:
            return 0
        return max(0, self._override_content_run - self.ok_streak)

    # ── Transitions ───────────────────────────────────────────────────────────

    def update(self, pred_label: str, user_unmuted: bool = False,
               user_muted: bool = False) -> str | None:
        """Feed one frame's prediction.

        Args:
            pred_label: 'ad', 'content', or 'neither'.
            user_unmuted: True if we had it muted but the user manually unmuted.
            user_muted: True if we had it unmuted but the user manually muted.

        Returns:
            'mute', 'unmute', or None.
        """
        if self.paused:
            return None

        if self.muted and user_unmuted:
            self._start_unmuted_override(MuteMode.OVERRIDE_AFTER_UNMUTE, self.unmute_delay)
            return None

        if not self.muted and user_muted:
            self._end_hold(HOLD_ENDED_BY_MANUAL_MUTE)
            self.mode = MuteMode.OVERRIDE_AFTER_MUTE
            self.ok_streak = 0
            return None

        if self.mode in UNMUTED_OVERRIDES:
            self._update_streaks(pred_label)
            if self.hold is not None:
                self._record_hold_frame()
            if self.ok_streak >= self._override_content_run:
                self.mode = MuteMode.UNMUTED
                self._end_hold(HOLD_ENDED_BY_CONTENT)
            return None

        if self.mode == MuteMode.OVERRIDE_AFTER_MUTE:
            return None  # only the user unmuting (above) ends it

        self._update_streaks(pred_label)

        if self.mode == MuteMode.UNMUTED and self.ad_streak >= self.mute_delay:
            self.mode = MuteMode.MUTED
            return 'mute'

        if self.mode == MuteMode.MUTED and self.ok_streak >= self.unmute_delay:
            self.mode = MuteMode.UNMUTED
            return 'unmute'

        return None

    def hold_unmuted(self, content_run: int):
        """Unmute, and ignore ad predictions until `content_run` content frames in a row.

        For a Wrong mute: the user has said Hush misread the screen, so it
        stays wary for longer than after an ordinary manual unmute.
        """
        self._start_unmuted_override(MuteMode.OVERRIDE_AFTER_WRONG_MUTE, content_run)
        self.ok_streak = 0
        self.hold = HoldStats(content_run=content_run)

    def cancel_override(self):
        """End an unmuted override now: go back to muting on ad predictions.

        A muted override isn't cancelled here; it ends when the tab is unmuted.
        """
        if self.mode not in UNMUTED_OVERRIDES:
            return
        self.mode = MuteMode.UNMUTED
        self.ad_streak = self.ok_streak = 0
        self._end_hold(HOLD_ENDED_BY_USER)

    def pause(self):
        self.paused = True

    def release(self):
        """Auto mute off: forget any mute or override and stop acting until resumed.

        The caller unmutes the tab; this keeps the FSM from thinking it's
        still muted when it's turned back on.
        """
        self._end_hold(HOLD_ENDED_BY_AUTO_MUTE_OFF)
        self.mode = MuteMode.UNMUTED
        self.ad_streak = self.ok_streak = 0
        self.paused = True

    def resume(self):
        self.paused = False

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _start_unmuted_override(self, mode: MuteMode, content_run: int):
        self.mode = mode
        self._override_content_run = content_run
        self.ad_streak = 0
        self.hold = None

    def _end_hold(self, reason: str):
        if self.hold is not None:
            self.hold.ended_by = reason
            self.hold = None

    def _record_hold_frame(self):
        hold = self.hold
        hold.frames += 1
        hold.longest_content_run = max(hold.longest_content_run, self.ok_streak)
        hold.longest_ad_run = max(hold.longest_ad_run, self.ad_streak)

    def _update_streaks(self, pred_label: str):
        if pred_label == 'ad':
            self.ad_streak += 1
            self.ok_streak = 0
        elif pred_label == 'content':
            self.ok_streak += 1
            self.ad_streak = 0
        else:  # 'neither' — reset both, hold current state
            self.ad_streak = 0
            self.ok_streak = 0
