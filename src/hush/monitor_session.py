"""The monitor's state and corrections, without Qt.

A MonitorSession owns what monitoring a stream involves: the pipeline (model
and mute state machine), the recent frames, the browser's manual mutes and
unmutes waiting for the next frame, the last correction (for undo), and a
missed ad being bracketed. The desktop and the phone drive the same session
through the same actions; HushApp only adds the windows around it.

The session mutes and unmutes the tab through the `audio` it's given (the
extension server, or the sandbox's synthetic source).
"""

import logging
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional, Protocol, Sequence

from hush.corrections import MissedAdRange, frames_for_seconds, last_mute_episode
from hush.frame_pipeline import CorrectionRecord, FramePipeline, FrameResult
from hush.monitor_bar import Flow, MonitorState, can_start_missed_ad
from hush.mute_fsm import HoldStats

logger = logging.getLogger(__name__)

# After a Wrong mute, stay unmuted until this much content in a row. Wrong
# mutes now come almost only from athlete bios, where the prediction flaps,
# and a bio usually cuts back to the game, not to an ad. So holding too long
# rarely costs anything (Missed ad covers it), while too short means
# another wrong mute.
WRONG_MUTE_HOLD_S = 30
# Wrong mute stays available this long after Hush unmutes on its own.
WRONG_MUTE_GRACE_S = 5


class Audio(Protocol):
    def mute(self) -> None: ...
    def unmute(self) -> None: ...


@dataclass(frozen=True)
class ProcessedFrame:
    result: FrameResult
    evicted: Optional[FrameResult]  # the oldest frame, if it aged out of the history


class MonitorSession:
    def __init__(self, audio: Audio, interval_s: Callable[[], float], history_size: int):
        """`interval_s` gives the current capture interval (it can change in Settings)."""
        self._audio = audio
        self._interval_s = interval_s
        self.pipeline: Optional[FramePipeline] = None
        self.history: deque[FrameResult] = deque(maxlen=history_size)
        self.frame_count = 0  # frames processed; never capped, unlike the history
        self.last_correction: Optional[CorrectionRecord] = None  # what undo reverses
        self.missed_ad: Optional[MissedAdRange] = None
        # The browser's mute or unmute (or Missed ad's), for the FSM's next frame.
        self._pending_user_muted = False
        self._pending_user_unmuted = False
        self._missed_ad_muted = False   # did the open missed ad mute the tab?
        self._corrected_mute_id: Optional[str] = None  # the mute Wrong mute last fixed

    # ── Frames ────────────────────────────────────────────────────────────────

    def process_frame(self, image_bytes: bytes, timestamp: str) -> Optional[ProcessedFrame]:
        """Classify a frame, let the FSM act, and keep it in the history.

        None when there's no model or monitoring is paused.
        """
        if self.pipeline is None:
            logger.warning("Frame received but no model loaded; dropping it")
            return None
        if self.pipeline.fsm.paused:
            return None

        hold = self.pipeline.fsm.hold
        result = self.pipeline.process_frame(
            image_bytes=image_bytes, timestamp=timestamp,
            user_unmuted=self._pending_user_unmuted, user_muted=self._pending_user_muted,
        )
        self._pending_user_unmuted = self._pending_user_muted = False
        if hold is not None and self.pipeline.fsm.hold is not hold:
            self._log_hold_end(hold)

        evicted = None
        if len(self.history) == self.history.maxlen:
            evicted = self.history[0]
            self.pipeline.delete_temp_file(evicted)
        self.history.append(result)
        self.frame_count += 1
        logger.info(
            "Frame #%d: pred=%s  P(ad)=%.1f%%  uncertain=%s  fsm_action=%s",
            self.frame_count, result.pred_label, result.prob_ad * 100,
            result.uncertain, result.fsm_action,
        )
        if result.fsm_action == "mute":
            self._audio.mute()
        elif result.fsm_action == "unmute":
            self._audio.unmute()
        return ProcessedFrame(result, evicted)

    def manual_mute_changed(self, muted: bool):
        """The tab was muted or unmuted by hand in the browser."""
        if muted:
            self._pending_user_muted = True
        else:
            self._pending_user_unmuted = True

    def connection_lost(self):
        self._pending_user_muted = self._pending_user_unmuted = False

    def relabel_frames(self, frames: Sequence[FrameResult], label: str):
        """Label frames chosen on the desktop; undoable."""
        self.last_correction = self.pipeline.relabel_frames(frames, label)

    def relabel_frame_by_id(self, frame_id: str, label: str):
        """Label one frame chosen on the phone; undoable."""
        result = next((r for r in self.history if r.frame_id == frame_id), None)
        if result is None:
            logger.info("Relabel: frame %s is no longer in history", frame_id)
            return
        self.relabel_frames([result], label)

    def undo_correction(self):
        if self.last_correction is None:
            logger.info("Undo: nothing to undo")
            return
        self.pipeline.undo_correction(self.last_correction)
        logger.info("Undo: restored %d frames", len(self.last_correction.frames))
        self.last_correction = None
        self._corrected_mute_id = None  # let Wrong mute be used again

    def reset(self):
        """Drop everything: unmute if Hush muted, delete temp frames, discard the model."""
        if self.pipeline is not None:
            if self.pipeline.fsm.muted or self._missed_ad_muted:
                # The FSM is being discarded; don't leave the tab muted with
                # nothing tracking it.
                logger.info("Unmuting before discarding muted monitor state")
                self._audio.unmute()
            for result in self.history:
                self.pipeline.delete_temp_file(result)
            self.pipeline.cleanup()
            self.pipeline = None
        self.history.clear()
        self.frame_count = 0
        self.last_correction = None
        self.missed_ad = None
        self._pending_user_muted = self._pending_user_unmuted = False
        self._missed_ad_muted = False
        self._corrected_mute_id = None

    # ── Wrong mute and the override ───────────────────────────────────────────

    def fixable_mute_episode(self) -> Optional[list[FrameResult]]:
        """The mute Wrong mute would fix: the last one, uncorrected, and still current.

        Current means Hush is still muted, or unmuted on its own less than
        WRONG_MUTE_GRACE_S ago. Wrong mute's job is to bring the sound back
        and label the mute in one go; once the sound is back, selecting the
        frames and pressing C does the labeling just as well.
        """
        episode = last_mute_episode(self.history)
        if episode is None or _mute_frame_id(episode) == self._corrected_mute_id:
            return None
        frames_after = next(i for i, f in enumerate(reversed(self.history)) if f is episode[-1])
        # The first frame after the episode is the one that unmuted.
        if frames_after and (frames_after - 1) * self._interval_s() >= WRONG_MUTE_GRACE_S:
            return None
        return episode

    def fix_wrong_mute(self):
        episode = self.fixable_mute_episode()
        if episode is None:
            logger.info("Wrong mute: no uncorrected mute episode in history")
            return
        if self.pipeline.fsm.muted:
            self._audio.unmute()
        # Even if Hush has unmuted on its own since: it misread the screen,
        # so it stays wary until the content is steady.
        content_run = frames_for_seconds(WRONG_MUTE_HOLD_S, self._interval_s())
        self.pipeline.fsm.hold_unmuted(content_run)
        logger.info("Wrong mute: override until %d content frames in a row (%d s)",
                    content_run, WRONG_MUTE_HOLD_S)
        self.relabel_frames(episode, "content")
        self._corrected_mute_id = _mute_frame_id(episode)
        logger.info("Wrong mute: marked %d frames as content (%s to %s)",
                    len(episode), episode[0].captured_at, episode[-1].captured_at)

    def cancel_override(self):
        """End an unmuted override now, whatever started it."""
        fsm = self.pipeline.fsm
        hold = fsm.hold
        fsm.cancel_override()
        if hold is not None:
            self._log_hold_end(hold)
        else:
            logger.info("Override cancelled by the user")

    def _log_hold_end(self, hold: HoldStats):
        """Evidence for tuning WRONG_MUTE_HOLD_S: how long holds last, and what they rode out."""
        logger.info(
            "Wrong-mute override ended by %s after %d frames (%.0f s): longest content run %d "
            "of %d needed, longest ad run ignored %d",
            hold.ended_by, hold.frames, hold.frames * self._interval_s(),
            hold.longest_content_run, hold.content_run, hold.longest_ad_run,
        )

    # ── Missed ad ─────────────────────────────────────────────────────────────

    @property
    def missed_ad_playing(self) -> bool:
        """A missed ad whose end still follows the newest frame."""
        return self.missed_ad is not None and self.missed_ad.is_open

    @property
    def flow(self) -> Flow:
        if self.missed_ad is None:
            return Flow.NONE
        return Flow.AD_PLAYING if self.missed_ad.is_open else Flow.AD_OVER

    def can_start_missed_ad(self) -> bool:
        """The one rule (monitor_bar.can_start_missed_ad), from the session's own facts."""
        fsm = self.pipeline.fsm if self.pipeline else None
        return can_start_missed_ad(MonitorState(
            mute_mode=fsm.mode if fsm else MonitorState().mute_mode,
            flow=self.flow, monitoring=fsm is not None, has_frames=bool(self.history),
        ))

    def start_missed_ad(self):
        if not self.can_start_missed_ad():
            logger.info("Missed ad: not started (one is open, no frames, or Hush has muted)")
            return
        self.missed_ad = MissedAdRange(self.history, self._interval_s())
        # Same path as a manual mute in the browser: the FSM holds the mute
        # until it's manually unmuted.
        self._missed_ad_muted = True
        self._audio.mute()
        self._pending_user_muted = True
        start, end = self.missed_ad.bounds(self.history)
        logger.info("Missed ad: range opened, start guessed by %s, %d frames back",
                    self.missed_ad.guess_method, end - start)

    def end_missed_ad(self):
        """The ad is over: fix the range's end if it's still moving, and unmute."""
        if self.missed_ad is None:
            return
        self.missed_ad.close(self.history)  # no-op once the end is pinned
        self._unmute_after_missed_ad()      # no-op unless Missed ad muted

    def nudge_missed_ad(self, edge: str, delta: int):
        if self.missed_ad is not None:
            self.missed_ad.nudge(self.history, edge, delta)

    def mark_missed_ad(self):
        if self.missed_ad is None:
            return
        rng = self.missed_ad
        self.end_missed_ad()
        frames = rng.frames(self.history)
        self.relabel_frames(frames, "ad")
        logger.info("Missed ad marked: %d frames; start guess=%s, moved %s frames",
                    len(frames), rng.guess_method, _signed(rng.start_moved_by(self.history)))
        self.missed_ad = None

    def cancel_missed_ad(self):
        if self.missed_ad is None:
            return
        self._unmute_after_missed_ad()
        self.missed_ad = None
        logger.info("Missed ad: range cancelled")

    def _unmute_after_missed_ad(self):
        """Undo the mute that Missed ad applied, through the manual-unmute path."""
        if not self._missed_ad_muted:
            return
        self._missed_ad_muted = False
        self._audio.unmute()
        if self._pending_user_muted:
            # No frame arrived since the mute, so the FSM never saw it.
            self._pending_user_muted = False
        else:
            self._pending_user_unmuted = True


def _signed(n: Optional[int]) -> str:
    return "?" if n is None else f"{n:+d}"


def _mute_frame_id(episode: list[FrameResult]) -> str:
    """Identifies a mute episode by the frame where Hush muted."""
    return next(r.frame_id for r in episode if r.fsm_action == "mute")
