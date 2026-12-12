# Desktop Corrections — Plan

**Status:** COMPLETE. Merged into `main` on 2026-12-12.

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

## Phase 4 — Instructions and a live strip

After a couple of weeks away, a held grid looked as if capture had stopped, and the notices didn't say what to do next.

### Instructions

The notice in the controls bar says what's happening and what to do:

| When | Text |
|---|---|
| After M, while the ad plays | Missed ad · collecting the ad's frames |
| After Ad over | Missed ad · N frames · click a frame to move the first or last frame |
| Frames selected, no missed ad | Grid held while frames are selected |

(Shortened once the bar's buttons named the actions; see below.)

"Select" is avoided on purpose for the missed ad: the range is one block whose ends you move, not a set of frames you toggle.

### Live strip

While the grid is held, a strip above it shows the frames that have arrived since, so it's obvious capture carries on.

- **A conveyor.** Newest on the left; each new frame pushes the rest right, and the oldest drops off the right end. It holds as many as fit the window width.
- **Half-size frames** (70 px wide, a quarter of the area) with the prediction color as a thin border and no caption.
- **A label** on its left: "Still capturing · N new frames", counting every frame since the grid was held, not just those shown. It replaces the old "N new frames" in the notice. Before the first new frame it says "Still capturing · no new frames yet".
- **Every held grid gets it,** not only missed ads. Not clickable: clicks would raise questions (does it extend the missed ad?) without a need yet.
- **Its row is always reserved in Monitor mode,** blank while the grid runs. If the strip appeared only when the grid is held, the first click on a frame would push the whole grid down under the pointer, which is the moving target Phase 1 exists to prevent.
- **Code.** `LiveDisplay.new_frames(history)` returns the frames since the freeze, newest first (`new_since_freeze` becomes its length). A small `LiveStrip` widget in `v2app.py` draws them; the prediction-color rule moves into one function that `FrameThumb` and the strip share.

### A bar that changes with each step

The buttons show what you can do now, instead of the same three buttons in different shades of disabled.

| Step | Left | Right |
|---|---|---|
| Normal | Missed ad (M) · Wrong mute (W) | Retrain |
| Frames selected, no missed ad | Missed ad (M) · Wrong mute (W) · Resume (Esc) | Retrain |
| Ad playing | Ad over (M) · Cancel (Esc) | Retrain, disabled |
| After Ad over | Mark as ad (A) · Cancel (Esc) | Retrain, disabled |

- **The first slot steps through the flow**: Missed ad → Ad over → Mark as ad, in place, so the next step is where you just clicked.
- **Wrong mute is hidden during a missed ad.** It moves to second place so that hiding it shifts nothing you're about to click.
- **One Esc button**, "Resume (Esc)" or "Cancel (Esc)", does what the Esc key does (`_on_escape`).
- **Retrain moves to the right end**: it acts on all corrections rather than fixing one. It's disabled, not hidden, during a missed ad, whose frames aren't labeled yet.
- **The notice gets shorter**, since the buttons name the actions: "Missed ad · collecting the ad's frames", "Missed ad · N frames · click a frame to move the first or last frame", and "Grid held while frames are selected".

- **No missed ad while Hush has muted.** Then the ad wasn't missed; an ad caught late is fixed by labeling its early frames. `HushApp._can_start_missed_ad()` is the one rule: `_start_missed_ad` refuses otherwise (so the M key and the phone follow it), the button is disabled with a tooltip saying why, and the phone gets `can_start_missed_ad` in its state to disable its button. A missed ad already under way isn't affected if the model then mutes. Because a start now always mutes, `_missed_ad_muted` is simply set at start.

This brings back a Mark button removed in the Phase 3 revision. The difference: it now appears only at the step where marking is the thing to do.

### Tests

- `LiveDisplay.new_frames`: empty when not frozen, newest first, all of them past the strip's capacity.
- The notice text in each state.
- The strip: hidden contents while the grid runs; shows new frames newest first while held; its count covers frames past its capacity; empties when the grid is released.

## Phase 5 — Stay unmuted after a Wrong mute until the game is back

During athlete bios the prediction flaps between ad and content. After a Wrong mute, Hush used to go back to normal after 3 content frames (6 s), then mute again on the next 2 ad frames, several times in one 2–3 minute bio. Bios are now essentially the only wrong mutes, and they're rarely followed by an ad: the broadcast cuts back to the game or the commentators.

So the two mistakes cost differently right after a Wrong mute. Ending the hold too early means more wrong mutes, which is likely and repeats. Ending it too late means missing an ad right after a bio, which is rare and fixed with Missed ad. That argues for a long hold, ended by sustained content rather than a short count.

- **The rule.** After a Wrong mute, Hush stays unmuted and ignores ad predictions until it has seen `WRONG_MUTE_HOLD_S` = 30 s of content in a row (frames computed from the capture interval, so it means the same at any interval).
- **It starts even if Hush had already unmuted on its own,** since the user has said it misread the screen.
- **A manual unmute in the browser is unchanged** (3 content frames). The wariness belongs to the explicit correction.
- **`MuteFSM.hold_unmuted(content_run)`** sets an unmuted override whose end needs `content_run` content frames, instead of `unmute_delay`. Wrong mute calls it directly rather than going through the manual-unmute flag, which would reset the run to `unmute_delay`.
- **The bar shows it.** While the override lasts, the notice reads "In OVERRIDE after Wrong mute, normal operation resumes after Ns more of steady content" (an ad prediction restarts the count, which is fine), and a **Cancel override** button ends it at once (`MuteFSM.end_hold`). The UI says "override", the word the header already uses; "hold" stays an internal name.
- **Every override is shown, not just this one.** Ad over and a missed ad's Cancel unmute through the manual-unmute path, which starts the ordinary override (3 content frames). The bar showed nothing for it, so with ads still predicted the header said OVERRIDE with no explanation and no way out. Now any unmuted override shows its countdown ("In OVERRIDE after an unmute, …") and Cancel override (`MuteFSM.override_frames_remaining`, `cancel_override`); a manual mute in the browser shows "… resumes when you unmute", with no Cancel.
- **Wrong mute is offered only while it's current:** while Hush is muted, or within `WRONG_MUTE_GRACE_S` = 5 s of Hush unmuting on its own. Its job is to bring the sound back *and* label the mute in one go; once the sound is back, select-then-C labels just as well. Before, it stayed lit for minutes after every correct mute, and since a Wrong mute now starts the 30 s override, a stale press costs more. `_uncorrected_mute_episode` became `_fixable_mute_episode`, used by the bar, the W key and the phone.
- **Missed ad stays available during an override.** It's the way out when a real ad follows a bio, which is what makes a long override safe. Starting one ends the override (logged).
- **Logging.** The FSM keeps stats for the hold (frames held, longest content run, longest ad run ignored); when the hold ends, the app logs them. After a few games this says whether 30 s is right.
- **Considered and dropped:** comparing frames to the footage before the episode (often the flapping starts mid-bio, so that footage is the bio itself), and clustering content frames to recognize "game" footage (more thresholds than it removes).

### Tests

- `MuteFSM.hold_unmuted`: ignores ad runs; a content run shorter than the hold doesn't end it; one that's long enough does; a later manual unmute still uses `unmute_delay`; the stats.
- Wrong mute while muted and after Hush unmuted both start the hold, with the run from the interval; the end of a hold is logged.

## Phase 6 — Named states, and a bar derived from them

Phase 5's "stuck override" bug wasn't stale UI: the bar was rebuilt from current state every time. It was an incomplete list of cases. The header asked "any override?", the bar asked "a Wrong-mute override?", each derived from flags in its own if/else chain, and nothing checked they agreed or that every state had something on screen. This phase makes that class of bug hard to write and easy to catch. No intended change in behavior.

- **`MuteFSM.mode`, a `MuteMode` enum**: `UNMUTED`, `MUTED`, `OVERRIDE_AFTER_UNMUTE`, `OVERRIDE_AFTER_WRONG_MUTE`, `OVERRIDE_AFTER_MUTE`. It replaces the `muted` / `override` / `_override_is_muted` flags, which become read-only properties derived from it, so nonsense combinations can't exist. `hold` (the stats) is present exactly in `OVERRIDE_AFTER_WRONG_MUTE`. `paused` stays separate (it freezes whatever the mode is) and becomes public.
- **New Qt-free `src/hush/monitor_bar.py`.** `MonitorState` is a frozen snapshot of everything the bar and header depend on: the mute mode, paused, connected, the missed-ad step (`Flow.NONE`, `AD_PLAYING`, `AD_OVER`), grid held, and a few facts (monitoring, has frames, Wrong mute available, training, override seconds left, missed-ad frame count). Pure functions derive from it: `bar_spec(state) -> BarSpec` (each button's text, visibility, enabled and tooltip, and the notice), `header_status(state)`, and `can_start_missed_ad(state)`. The bar texts move there too.
- **`HushApp`** builds the state in one method (`_monitor_state`) and applies the spec (`_update_live_controls` shrinks to applying it). The header, the phone's status and `_can_start_missed_ad` use the same functions, so they can't disagree.
- **Not a framework.** No `QStateMachine`: an enum, a snapshot, and pure functions are enough and stay readable.

### Tests

- `test_monitor_bar.py` walks **every combination** of mute mode × flow × grid held × paused × the booleans, and checks rules rather than examples:
  - every state other than plain monitoring shows a notice;
  - whenever the header says OVERRIDE outside a missed ad, the bar offers Cancel override (unmuted overrides) or says it ends when you unmute (a manual mute);
  - the Esc button shows exactly when a missed ad is open or the grid is held, and reads Cancel during a missed ad;
  - Ad over shows only while the ad plays, Mark as ad only after Ad over;
  - Wrong mute is hidden during a missed ad and enabled only when available;
  - Retrain is disabled during a missed ad or training;
  - without a model, no button is enabled;
  - Missed ad can start only when not muted.
- `MuteFSM` tests check `mode` alongside the existing assertions; the existing app and phone tests carry over unchanged as the safety net.

## Phase 7 — Catching up after a release

Releasing a held grid used to jump straight to the newest frames, which was jarring and didn't show what had happened. Now the frames waiting in the strip move into the grid over about a second, without holding anything up.

- `LiveDisplay.thaw(history)` starts a catch-up from the newest frame that was held; `advance(history, n)` moves n more frames in; `layout_frame_count` gives the grid the count as of the newest frame shown, so the top row fills right to left as usual. `new_frames` covers the frames not yet shown, so the strip drains as the grid fills.
- The app paces it with a timer: at most `CATCH_UP_MAX_STEPS` (12) steps over `CATCH_UP_DURATION_MS` (1 s), several frames per step when many are waiting. Monitoring and muting carry on; a frame arriving meanwhile joins the queue. No slide animation during a catch-up (its steps come faster than a slide).
- A click during a catch-up holds exactly what's on screen. Freezing for a missed ad (`at_least`) skips the rest of the catch-up, since it wants everything up to the newest frame.
- **Fades.** Every frame that enters the grid fades in over `FADE_S` (0.25 s), in normal operation as well as during a catch-up; a frame leaving the strip fades out where it was. The grid rebuilds its tiles on every redraw, faster than a fade during a catch-up, so the app keeps each fade's start time by frame id and resumes it on the new tile. The strip reuses the tiles of frames that stay and fades the leaving ones out behind the others. Nothing fades on the first draw after starting or switching mode.
- **During a catch-up the strip only drains.** A frame arriving from the stream would otherwise enter the strip's left end and shift every tile right while the drain takes tiles off the right end. Instead it skips the strip (`LiveDisplay.strip_frames`) and joins the end of the queue; it lands in the grid in its turn, in the slot its place in the frame count gives it, the same as in normal operation. The grid never moved for it anyway: its layout follows the frames shown.
- **A thumbnail cache.** The grid reloaded every thumbnail from disk on every redraw, and a catch-up redraws about 12 times a second. `_thumbnail(path, w, h)` scales once and keeps the result in `QPixmapCache`, keyed by path, size and modification time; the grid and the strip both use it.

## Phase 8 — Standard selection rules, and dragging

A click meant two things: toggling a frame normally, moving the nearer edge during a missed ad. Now it means one thing everywhere, by the standard Mac rules, and a drag selects a run.

| Action | Selects |
|---|---|
| Click | just this frame |
| Shift-click | the run from the anchor to this frame |
| Drag | the run from where you pressed to where the pointer is, in time order (like selecting text, not a rectangle: a box across rows of a time-ordered grid isn't a stretch of time) |
| ⌘-click / ⌘-drag | adds or removes a frame or run |

- **`SelectionManager`**: `click(idx, keys, shift, toggle)`, `drag_to(idx, keys)`, `set_anchor(key)`. The anchor is a key, not an index, so it survives a grid that shifts. `last_clicked_idx` is gone; zoom opens on the anchor.
- **A missed ad is plain selection.** The selected frames are the range (`MissedAdRange.set_frames` replaces `move_nearer_edge`; while open, only the start is set). When Hush selects the range itself (start, Ad over, a phone nudge), the anchor goes on its newest frame, so one shift-click on the true first frame fixes the start; click the last frame then shift-click or drag to the first sets both. ⌘ acts like a plain click there, since a missed ad is one unbroken run.
- **Tiles update in place.** A drag needs the pressed tile alive (it receives the mouse moves), but the grid used to rebuild on every selection change. Clicks and drags now restyle tiles (`FrameThumb.set_selected`) instead.
- **Auto-scroll**: dragging within 40 px of the grid's top or bottom scrolls it.
- Texts: the bottom legend and the after-Ad-over notice describe the new rules.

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
