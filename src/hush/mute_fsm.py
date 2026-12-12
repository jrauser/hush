"""Streak-based mute state machine.

Pure logic — no I/O, no GUI, no subprocess. Call update() with each
new predicted label. The FSM returns what to do ('mute', 'unmute', or None);
the caller decides how to act on it.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass
class HoldStats:
    """What happened during a hold after a Wrong mute, for the log."""
    content_run: int               # content frames in a row needed to end it
    frames: int = 0
    longest_content_run: int = 0
    longest_ad_run: int = 0        # ad predictions it ignored, in a row
    ended_by: Optional[str] = None  # HOLD_ENDED_BY_* once it's over


HOLD_ENDED_BY_CONTENT = "steady content"
HOLD_ENDED_BY_MANUAL_MUTE = "a manual mute"
HOLD_ENDED_BY_USER = "the user"


class MuteFSM:
    def __init__(self, mute_delay=2, unmute_delay=3):
        self.mute_delay = mute_delay
        self.unmute_delay = unmute_delay
        self.muted = False
        self.override = False
        self.ad_streak = 0
        self.ok_streak = 0
        self._paused = False
        # Tracks whether the override was caused by a manual mute (persistent)
        # vs a manual unmute (clears after content run).
        self._override_is_muted = False
        # Content frames in a row that end an unmuted override.
        self._override_content_run = unmute_delay
        # Set while holding after a Wrong mute (see hold_unmuted).
        self.hold: Optional[HoldStats] = None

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
        if self._paused:
            return None

        # User override detection: they manually unmuted while we had it muted
        if self.muted and user_unmuted:
            self._start_unmuted_override(self.unmute_delay)
            return None

        # User override detection: they manually muted while we had it unmuted
        if not self.muted and user_muted:
            self._end_hold(HOLD_ENDED_BY_MANUAL_MUTE)
            self.override = True
            self._override_is_muted = True
            self.muted = True
            self.ok_streak = 0
            return None

        # While in override from manual unmute, wait for a content run to re-engage
        if self.override and not self._override_is_muted:
            self._update_streaks(pred_label)
            if self.hold is not None:
                self._record_hold_frame()
            if self.ok_streak >= self._override_content_run:
                self.override = False
                self._end_hold(HOLD_ENDED_BY_CONTENT)
            return None

        # While in override from manual mute, stay hands-off until user unmutes.
        # Only a user_unmuted event (above) clears this — not a content run.
        if self.override and self._override_is_muted:
            return None

        self._update_streaks(pred_label)

        if not self.muted and self.ad_streak >= self.mute_delay:
            self.muted = True
            return 'mute'

        if self.muted and self.ok_streak >= self.unmute_delay:
            self.muted = False
            return 'unmute'

        return None

    def hold_unmuted(self, content_run: int):
        """Unmute, and ignore ad predictions until `content_run` content frames in a row.

        For a Wrong mute: the user has said Hush misread the screen, so it
        stays wary for longer than after an ordinary manual unmute.
        """
        self._start_unmuted_override(content_run)
        self.ok_streak = 0
        self.hold = HoldStats(content_run=content_run)

    @property
    def override_is_muted(self) -> bool:
        """In an override that holds the tab muted until the user unmutes it."""
        return self.override and self._override_is_muted

    def override_frames_remaining(self) -> int:
        """Content frames still needed to end an unmuted override (else 0)."""
        if not self.override or self._override_is_muted:
            return 0
        return max(0, self._override_content_run - self.ok_streak)

    def cancel_override(self):
        """End an unmuted override now: go back to muting on ad predictions.

        A muted override isn't cancelled here; it ends when the tab is unmuted.
        """
        if not self.override or self._override_is_muted:
            return
        self.override = False
        self.ad_streak = self.ok_streak = 0
        self._end_hold(HOLD_ENDED_BY_USER)

    def _end_hold(self, reason: str):
        if self.hold is not None:
            self.hold.ended_by = reason
            self.hold = None

    def _start_unmuted_override(self, content_run: int):
        self.override = True
        self._override_is_muted = False
        self._override_content_run = content_run
        self.muted = False
        self.ad_streak = 0
        self.hold = None

    def _record_hold_frame(self):
        hold = self.hold
        hold.frames += 1
        hold.longest_content_run = max(hold.longest_content_run, self.ok_streak)
        hold.longest_ad_run = max(hold.longest_ad_run, self.ad_streak)

    def pause(self):
        self._paused = True

    def resume(self):
        self._paused = False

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
