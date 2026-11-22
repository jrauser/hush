# Desktop Corrections — Plan

**Status:** IN PROGRESS. Phases 1–3 built and verified in the sandbox (Phase 1 also on a live stream); awaiting a live-stream check of Phases 2–3 before merging to `main`.

---

## Overview

Bring the phone remote's corrections into the desktop's Monitor mode (see `08desktop_corrections_sketch.md`):

- **Wrong mute**, **Missed ad** / **Ad over**, and **Retrain** buttons, with the shortcuts W, M and Ctrl+Z.
- **Missed-ad bracketing** in the grid. The guessed range comes pre-selected, you adjust it by clicking and shift-clicking, and A marks it. The range is shared with the phone.
- **A grid that holds still while anything is selected.** Monitoring carries on underneath.
- **Selection that survives relabeling,** in both modes. Esc clears it and resumes the display.
- **Status-bar feedback** for the last correction, training progress, and the active model's AUC.

Almost no new correction logic is needed. Feature 07 put Wrong mute, Missed ad, Undo and Retrain into `HushApp` methods, though they're named and gated as phone-only. This feature renames them as plain app actions and gives them a desktop UI. The real new work is the frozen display and keeping the grid's selection and the missed-ad range in step.

The work ships in three phases, on a `desktop-corrections` branch. Each phase is usable and tested on its own.

---

## Phase 1 — Sticky selection and a grid that holds still

This phase stands alone and is useful even without the rest.

### Track the selection by a key that doesn't change

`SelectionManager` stores file paths. A live frame's first relabel moves its file from the temp dir to `screenshots/`, so a path-keyed selection would silently lose every frame it just relabeled.

- New `HushApp._sel_key(result) -> str`. In Monitor mode it returns `result.frame_id` (the file name, which survives the move). In Training Data mode it returns `result.path`; there, files never move and paths are the DB keys.
- Every `is_selected(result.path)`, `deselect(…path)`, `_visible_keys()` and zoom-sync call goes through `_sel_key`. That's about eight call sites in `v2app.py`.

### Keep the selection after relabeling

> **Changed after Phase 2 verification:** in Monitor mode, labeling now releases the selection, so the grid catches up. See the notes. Training Data mode still keeps it.

- `_relabel_selected_live` and `_relabel_selected_bulk` stop calling `self._sel.clear()`.
- In Training Data mode, a filter can hide frames you just relabeled (for example "Unlabeled"). After `_apply_bulk_filter`, the selection is pruned to the keys still visible, using a new `SelectionManager.retain(keys)`. That way the next keypress can never relabel frames you can't see.
- Esc already clears the selection (`keyPressEvent`). Phase 1 also makes it resume the display.

### Freeze the live display while anything is selected

The freezing logic goes in a small Qt-free class in a new `src/hush/live_display.py`:

```python
class LiveDisplay:
    """Which frames the desktop's live grid shows; frozen while a selection exists."""
    def visible(self, history) -> list[FrameResult]     # newest first, at most LIVE_DISPLAY_SIZE
    def freeze(self, history)                           # snapshot the visible frames
    def thaw(self)
    @property
    def frozen(self) -> bool
    def new_since_freeze(self, history) -> int          # for "6 new frames"
    def must_thaw_before_evicting(self, frame) -> bool  # frame is on screen and about to age out
```

- `HushApp` freezes the display when the selection goes from empty to non-empty, and thaws it when the selection is cleared. There's one hook, `_on_selection_changed()`, called after every selection change.
- While the display is frozen, `_render_live_grid` draws the snapshot. Placeholder rows and the slide-down animation are skipped. Both are about new frames arriving, and none are shown.
- A new frame still goes through the pipeline, the FSM, muting and the phone snapshot as usual. Only the redraw is skipped, apart from the header notice.
- **The header notice** reads "Display paused · N new frames · Esc to resume". It's a label in the live controls bar (Phase 2) and is hidden when the display isn't frozen.
- **Eviction.** Phase 3 of feature 07 deselects a frame when it scrolls off the display. That has to be skipped while frozen, because nothing scrolls. Instead, when a frame that's on screen is about to be evicted from history (after about 110 new frames, roughly 4 minutes), the app clears the selection, thaws the display and logs why.
- **Thawing** resets `_prev_n_placeholders`, so the grid redraws cleanly without a spurious slide.

### Undo in Monitor mode

- Desktop live relabels now record `_last_correction`, the same as phone actions, so the phone also shows "Marked N frames" for them.
- Ctrl+Z in Monitor mode runs the shared undo. Today it only works in Training Data mode.

### Tests

- **`test_live_display.py`** (no Qt):
  - visible frames come newest first, capped;
  - freezing holds the snapshot while history grows;
  - the new-frame count;
  - thawing;
  - `must_thaw_before_evicting`.
- **`test_selection.py`:** `retain()`.
- **Handler tests in the `FakeApp` style:**
  - a relabel keeps the selection, keyed by frame id, even though the file moved;
  - Training Data mode prunes frames the filter hides;
  - Esc clears and thaws;
  - Ctrl+Z in Monitor mode undoes a desktop relabel.

---

## Phase 2 — Shared actions, buttons, shortcuts, feedback

### Rename the phone handlers as app actions

| Now | Becomes |
|---|---|
| `_remote_wrong_mute` | `_fix_wrong_mute` |
| `_remote_undo` | `_undo_correction` |
| `_remote_pause` | (removed; dispatch calls `_toggle_pause_live`) |
| `_remote_relabel` | `_relabel_frame_by_id` |
| `_remote_missed_ad_start` / `_end` / `_nudge` / `_mark` / `_cancel` | `_start_missed_ad` / `_end_missed_ad` / `_nudge_missed_ad` / `_mark_missed_ad` / `_cancel_missed_ad` |
| `_remote_retrain` | `_retrain` |

The gate that only allows these in Monitor mode with a model loaded, plus the redraw and status update afterwards, moves out of `_on_remote_command` into one `_run_correction(action, **args)`. The phone dispatcher and the desktop buttons and keys both call it, so neither side can skip a check the other makes.

### A live controls bar

The header is already a single crowded row: status, info, the mode toggle, Models, Settings, Pause. Rather than squeeze three more buttons into it, Monitor mode gets its own controls bar under the header. This mirrors the bulk controls bar that Training Data mode already has, and it's shown only in Monitor mode. It holds:

| Control | Shortcut | Notes |
|---|---|---|
| **Wrong mute** | W | Disabled when there's no uncorrected mute episode. |
| **Missed ad** | M | While a range is open, the button becomes **Ad over**, with the same shortcut. |
| **Retrain** | — | Disabled while training. The Train Model dialog is still available from Models. |
| Display-paused notice | Esc | From Phase 1. |

This is a deviation from the sketch's "next to Pause". Pause itself stays where it is, because it's the shared action button for both modes.

The bar's enabled state is updated in `_update_status_live()`, the same place the phone snapshot is built, so the desktop and the phone always agree.

### Status-bar feedback

`_update_status_live()` already rewrites the status bar on every frame, so a transient message would be overwritten within 2 s. Instead, the composed message gains:

- **The last correction:** "Marked 7 frames as content · Ctrl+Z to undo", or "Marked 12 frames as ad · Ctrl+Z to undo". It stays until undone or replaced.
- **Training:** the same text the phone shows ("Training: extracting features 40%", "New model active: AUC 0.970 (was 0.950)").
- **The active model:** replaced by `_describe_model()` (name · AUC). That keeps the desktop and phone wording the same.

### Tests

- Every phone command still reaches the same action. The existing `test_remote_commands.py` covers this once the method names are updated.
- The desktop buttons and keys call `_run_correction` with the right action. These are offscreen-Qt tests, like `test_settings_dialog.py`: build a `HushApp` with a stubbed server, then send key events and clicks.
- The bar's enabled state follows the app state: Wrong mute is disabled with no episode, Missed ad switches to Ad over, and Retrain is disabled while training.

---

## Phase 3 — Missed-ad bracketing in the grid

> **Revised after trying it in the sandbox (2026-11-21).** The first version froze the grid as soon as M selected the range, so you couldn't see the range grow while the ad played, and A then marked frames you'd never seen. Shift-click editing of a span was also awkward: trimming the start meant clicking frames off one at a time. The revision below ("Phase 3 revision") replaces the parts of this section it contradicts; the original is kept for the record.

### The range and the selection stay in step

The missed-ad range is shared with the phone, so it stays the single source of truth. While a range is open, the desktop selection mirrors it:

- **Start (M or the button)** opens the range as today, then selects exactly its frames. The selection becomes non-empty, so the grid freezes and holds still for bracketing.
- **Desktop clicks → range.** After any click or shift-click while a range is open, the range's edges are set to the **span** of the selection: its oldest and newest selected frames. A selection with gaps is filled in, because a missed ad is one contiguous run. The selection is then re-synced to the span, so what you see is exactly what will be marked.
- **Phone nudges → selection.** After a phone nudge, the selection is reset to the range's frames.
- **New method** `MissedAdRange.set_span(history, start_id, end_id)` pins both edges, and keeps start ≤ end.
- **The desktop shows the range at the moment it's frozen.** If the end is still following the newest frame, the desktop shows it at freeze time. The phone continues to show it live.

### Ad over and Mark

- **Opening and closing are two separate things.** Today `_end_missed_ad` returns early unless the range's end is still following the newest frame. But a desktop span edit pins the end while the ad may still be playing and the tab muted. So Ad over will always pin the end (a no-op if it's already pinned) and always unmute (a no-op if this flow didn't mute). Whether the range is open no longer decides whether to unmute; `_missed_ad_muted` already tracks that.
- **A, or a Mark button, marks the range** while one is open, through `_mark_missed_ad` (log line, undo record, unmute if needed). It doesn't go through the generic selection relabel. After marking, the selection stays on the marked frames, per Phase 1.
- **Other label keys** (C/N/X) while a range is open cancel the range first, then relabel the selection as usual. The only way to mark a missed ad is to label it as ad.
- **Esc while a range is open** cancels the range (unmuting if it muted), clears the selection, and resumes the display. That's the same as the phone's Cancel. The display-paused notice says "Esc to cancel" in this state.

### Tests

- **`MissedAdRange.set_span`:**
  - ordinary spans;
  - reversed arguments;
  - ids no longer in history.
- **Handler tests:**
  - M selects the guessed range and freezes the grid;
  - a shift-click that extends the start moves the range's start;
  - a gap in the selection is filled to the span;
  - a phone nudge updates the selection;
  - A marks the range and logs the guess offset;
  - C cancels the range and relabels;
  - Esc cancels and unmutes;
  - Ad over after a desktop span edit still unmutes.

### Phase 3 revision

- **While the ad plays, the grid keeps running.** M opens the range and selects its frames, but the grid doesn't freeze. Each new frame joins the selection as it arrives. The rule from Phase 1 becomes: hold the grid still while anything is selected, *except while a missed ad's end is still following the newest frame*. `HushApp._sync_live_display()` applies the rule; it runs on every selection change and after every correction.
- **Ad over holds the grid still with the whole range in view.** `LiveDisplay.freeze` takes `at_least`, so the held view can be longer than the usual 40 frames: the range plus `MISSED_AD_CONTEXT_FRAMES` (4) before it. The grid scrolls so the range's start is visible.
- **A click moves the nearer edge.** `MissedAdRange.move_nearer_edge(history, frame_id)` replaces `set_span`: a click inside the range trims it, a click outside stretches it, a tie moves the start, and while the range is open only the start moves (the end follows the newest frame). Shift makes no difference. There is no generic selection editing during a missed ad.
- **No Mark ad button.** A is the label key it always is; during a missed ad it marks the range, which is the selection. The bar is back to Wrong mute, Missed ad / Ad over, and Retrain.
- **The notice** says "Missed ad · N frames · M when it's over · Esc to cancel" while the ad plays, and "… click to move an edge · A to mark · Esc to cancel" after Ad over.
- **Labeling releases the selection** in Monitor mode, and so does a missed ad ending (marked or cancelled, on either device). C/N/X during a missed ad relabel the selection, then cancel the range.
- `_missed_ad_playing()` is again just "the range is open": nothing but Ad over can pin the end now.

---

## Implementation order

1. **Phase 1**, sticky selection and the frozen display. Commit, then try it with normal relabeling.
2. **Phase 2**, shared actions, the controls bar, shortcuts and feedback. Commit.
3. **Phase 3**, bracketing in the grid. Commit, then verify in the real app, and merge to `main` only after that (per `CLAUDE.md`).

After each phase: ruff, the full test suite, `08desktop_corrections_notes.md`, `README.md` (Monitor-mode controls and shortcuts) and `STATUS.md`.

---

## Non-goals

- **The phone's full-screen viewer on the desktop.** The zoom window already does this.
- **Freezing the phone grid.** The phone shows all 150 frames and has its own viewer.
- **Freezing the grid in Training Data mode.** That grid doesn't move while you're browsing; it only moves during a capture, and that's unchanged.
- **Multi-level undo.**

## Decisions (resolved at review)

1. **A separate Monitor-mode controls bar** holds Wrong mute, Missed ad / Ad over and Retrain. Pause stays in the header.
2. **Esc while bracketing cancels the missed ad**, unmuting if needed, and resumes the display.
3. **The shortcuts are W (Wrong mute) and M (Missed ad / Ad over).**
