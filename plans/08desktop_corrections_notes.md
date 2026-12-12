# Desktop Corrections — Notes

## Phase 1: sticky selection and a grid that holds still (2026-11-21)

- **`live_display.py`** holds `LiveDisplay`, which has no Qt. It returns the newest-first, capped frames, or, while frozen, the frames that were on screen when it froze.
  - It also counts frames that have arrived since the freeze, for the notice.
  - It records the app's frame count at freeze time, so the grid keeps its placeholder layout and nothing shifts sideways.
- **`SelectionManager` changes.**
  - It takes an optional `on_change` callback, called only when the selection really changes.
  - `retain(keys)` drops keys that are no longer visible.
  - `HushApp._on_selection_changed()` freezes the display when anything is selected and thaws it when the selection empties. Every existing path, including Esc, mode switches and teardown, reaches it, without sprinkling calls around the app.
- **Live selection is keyed by `frame_id`** (`HushApp._sel_key`). A live frame's first relabel moves its file into `screenshots/`, so a path-keyed selection lost it. Training Data mode keeps paths, because files never move there and the path is the DB key.
  - `ZoomWindow.navigated` now emits the `FrameResult` instead of its path, so the zoom-sync code can compute the right key.
- **Relabeling no longer clears the selection.**
  - In Training Data mode, `_apply_bulk_filter(clear_selection=False)` is followed by `retain(visible keys)`. Frames that a filter like "Unlabeled" now hides drop out of the selection, so a keypress can't relabel frames you can't see.
- **Eviction.** Feature 07 deselected a frame when it scrolled off the 40-frame display. That's gone, because nothing scrolls while something is selected. Instead, if a frame that's on the frozen display is about to age out of the 150-frame history, the app clears the selection (which thaws the display) and logs why.
- **The display-paused notice** lives in a new Monitor controls bar (`_live_controls`), styled like Training Data mode's bar. In this phase the bar is shown only while the display is paused. Phase 2 adds its buttons and keeps it visible.
- **Undo in Monitor mode.** Desktop live relabels now record `_last_correction`, so the phone also shows "Marked N frames" for them. Ctrl+Z and the zoom window's undo in Monitor mode run the shared correction undo.
- **Teardown clears the selection.** Otherwise a frozen display could keep showing frames from a pipeline that's been discarded, for example after loading a model with a different extractor.
- **Tests.**
  - `test_live_display.py` and new `test_selection.py` cases are plain unit tests.
  - `test_live_grid.py` is the first test of a real `HushApp`. It runs offscreen, with the extension server patched out and the shared fake pipeline. It covers:
    - freezing, and the notice text;
    - Esc resuming the display;
    - monitoring continuing while frozen;
    - thawing before a shown frame ages out;
    - the selection surviving a relabel that moves the file;
    - Ctrl+Z;
    - the Training Data filter pruning.
  - Training Data mode drops DB rows whose files are missing, so those tests write real JPEGs. An early version passed for the wrong reason because it didn't.
  - The suite went from 299 to 316 tests.
- **Verified in the real app (2026-11-21):**
  - selecting freezes the grid while the notice counts new frames;
  - a relabeled frame stays selected;
  - Esc catches the grid up;
  - Ctrl+Z undoes a desktop relabel.

## Phase 2: shared actions, controls bar, shortcuts, feedback (2026-11-21)

- **Renames.** The phone handlers are now plain app actions: `_fix_wrong_mute`, `_undo_correction`, `_relabel_frame_by_id`, `_start_missed_ad` / `_end_missed_ad` / `_nudge_missed_ad` / `_mark_missed_ad` / `_cancel_missed_ad`, and `_retrain`. `_remote_pause` is gone; the phone's pause command calls `_toggle_pause_live` directly.
- **One gate.** `_run_correction(action, **args)` holds the gate (Monitor mode, with a model loaded) and the refresh afterwards (grid, status, phone snapshot). The phone dispatcher, the buttons, W/M and Ctrl+Z all go through it.
- **The Monitor controls bar** is now always visible in Monitor mode. Its enabled states are set in `_update_live_controls()`, which `_update_status()` calls in both modes alongside the phone snapshot, so the desktop and the phone always agree.
  - **Wrong mute (W)** is enabled only when there's an uncorrected mute.
  - **Missed ad (M)** becomes **Ad over (M)** while a range is open. Once the range is closed but not yet marked, it's disabled.
  - **Retrain** is disabled while training.
  - The display-paused notice sits on the bar's right side.
  - The buttons use `Qt.FocusPolicy.NoFocus`, so clicking one doesn't take keyboard focus away from the grid's key handling.
- **Interim limitation.** Until Phase 3, a missed-ad range started on the desktop can only be marked from the phone. The desktop can start it, end it (Ad over) and undo, but not mark it.
- **The status bar** adds the training text while training or after it finishes, and "Marked N frames as X · Ctrl+Z to undo" for the last correction. The model part shows `_model_summary` (name · AUC), which is computed once per model load, not on every frame.
- **`RETRAIN_NOTES`** now reads "Retrained from Hush's Retrain button", since the button isn't only on the phone any more.
- **Tests.** `test_live_grid.py` gained offscreen tests of the bar, W, M, Retrain, the gate, and the status-bar text. The suite went from 316 to 324 tests.
- **Not yet verified in the real app.** Phase 2 passes its tests but hasn't been tried in the running app. Still to check: W after a real wrong mute; M starting a range (mutes) and Ad over ending it (unmutes); Retrain from the bar; the status-bar messages; and the bar being hidden in Training Data mode.
- **Paused here.** Work stopped after Phase 2 to build a sandbox mode on its own branch, so that these corrections can be tested without waiting for real mistakes and without writing to the real `hush.db`.

## Rebased onto main (2026-11-21)

Work paused after Phase 2 to build the sandbox (feature 09). The branch was then rebased onto `main` so it has the sandbox. It had never been pushed, so rewriting its two commits was safe. Conflicts:
- `v2app.py`: imports, and `_update_status` now calls both `_update_live_controls()` and the sandbox bar;
- the test fakes: `_sandbox_controls`, plus `models_dir` and `sandbox_dir` in `test_live_grid.py`'s args;
- the sandbox tests used the phone-handler names that Phase 2 renamed.

The retrain handler's `model_out` (from 09) carried over through the rename. Both rebased commits pass the suite on their own.

## Phase 3: missed-ad bracketing in the grid (2026-11-21)

- **The selection mirrors the range.** `_run_correction` calls `_select_missed_ad()` after any action while a range exists, so a range started or nudged from the phone or the desktop is selected on the desktop. Selecting it freezes the grid, through Phase 1's hook.
  - Only frames the grid shows are selected. While the end still follows the newest frame, frames that arrived after the freeze are in the range but not on screen, as the plan says ("the desktop shows the range at the moment it's frozen").
- **Desktop clicks move the range.** `_on_thumb_clicked` calls `_move_missed_ad_to_selection()`, which uses the new `MissedAdRange.set_span` to set the edges to the oldest and newest selected frames, then re-selects the span, so gaps are filled.
  - With the selection empty, the range stays put and stays selected.
  - Clicking a frame inside the range is a no-op (the gap refills). Clicking an edge frame shrinks the range by one. Clicking outside extends it, even without shift.
- **New `SelectionManager.replace(keys)`.** It fires `on_change` only on a real change.
- **Ad over is decoupled from `is_open`.**
  - `_end_missed_ad` always closes (a no-op once the end is pinned) and always unmutes (a no-op unless Missed ad muted).
  - `_missed_ad_playing()` (open, or still muted by Missed ad) decides whether M and the button mean Ad over. So after a desktop click pins the end while the ad plays, the button still reads Ad over (M).
  - `_mark_missed_ad` and `_cancel_missed_ad` now always call the unmute path, rather than only when the range is open.
- **Keys while a range exists:**
  - A marks the range (`_mark_missed_ad`: log line with the guess offset, undo record, unmute).
  - C/N/X relabel the selection, then cancel the range.
  - Esc cancels, unmutes, clears and resumes. The paused notice reads "Esc to cancel the missed ad".
- **A Mark ad (A) button** in the controls bar, enabled while a range exists.
- **Checked offscreen in the sandbox** (an image of the window): after M, frames #10–#14 were selected in yellow, the grid was frozen with "3 new frames · Esc to cancel the missed ad", and Ad over and Mark ad were enabled.
- **Tests.**
  - `test_corrections.py`: `set_span` (pins, either order, one frame, a gone frame raises, keeps the guess for logging).
  - `test_selection.py`: `replace`.
  - `test_live_grid.py` `TestBracketing`: M selects and freezes; clicking an older frame moves the start; gaps are filled; an empty selection keeps the range; a phone nudge updates the selection; A marks and logs; the Mark button; C cancels then relabels; Esc cancels, unmutes and resumes; Ad over still unmutes after a desktop edit; Mark is disabled without a range.
  - The suite went from 369 to 387 tests.

## Verifying Phase 2 in the sandbox (2026-11-21)

- **Worked:** W on a forced wrong mute; M then M mutes and unmutes; Retrain from the bar.
- **Changed: labeling in Monitor mode releases the selection.** With Phase 1's sticky selection, a keystroke label left the grid frozen until Esc, which felt wrong once the grid holds still while anything is selected. The status bar already says what was marked, and Ctrl+Z still undoes it without a selection. This reverses the sketch's "selection sticks after relabeling" for Monitor mode only; Training Data mode doesn't freeze, so it keeps the selection.
  - `_relabel_selected_live` clears the selection.
  - `_run_correction` clears the selection when a missed-ad range ends, so marking or cancelling from either the desktop or the phone releases the grid. That also fixes Phase 3's loose end where a phone cancel left the desktop frozen.
  - C/N/X while a range exists now relabel first, then cancel the range, because cancelling clears the selection.
  - Tests: relabel releases and resumes; A releases; C labels the range's frames as content; a phone cancel releases. 388 tests.

## Phase 3 revision (2026-11-21)

Trying the first version in the sandbox showed two problems (see the plan's "Phase 3 revision"): the frozen grid hid a range that kept growing, so A marked frames you'd never seen, and trimming the start with shift-click meant deselecting frames one at a time, because every gap got filled back in.

- Built as planned: a running grid while the ad plays, a held grid with the whole range at Ad over, nearer-edge clicks, no Mark ad button.
- **Found while checking it offscreen:**
  - After Ad over, the selection only covered the newest 40 frames: `_select_missed_ad` ran before the display grew to fit the range. `_sync_live_display` now re-selects right after freezing.
  - The scroll to the range's start fell one row short. The live grid's height rounded its row count down (`total_cells // n_cols`), so a partly filled last row lay outside the scroll area. That was an old bug in both live and bulk-capture grids, hidden because the last row rarely mattered; it now rounds up.
- In the offscreen check the start guess came from the fixed-lookback fallback, because the test pipeline's features aren't CLIP's. The real sandbox uses CLIP, so the change-point guess applies there.
- Tests: `TestMoveNearerEdge` (9) replaces `TestSetSpan`; `TestBracketing` is split into while-playing and after-Ad-over classes; `LiveDisplay.freeze(at_least=…)`. 400 tests.

## Verifying Phase 3 in the sandbox (2026-11-21)

- **Worked:** the revised flow end to end; Ctrl+Z after A; C/N/X after Ad over; Esc while the ad plays; A while the ad plays; moving the end and stretching the start with clicks.
- **Switching to Training Data mid-missed-ad** drops the live history and the range, and unmutes. That's the long-standing teardown on leaving Monitor, not new, and no feature is needed.
- **The phone remote in the sandbox** needs `--remote-port` (or Settings), because the on/off setting lives in the empty sandbox database. Left as is.
- **Phone and desktop together** work: a range started or nudged on the phone shows on the desktop, and marking or cancelling on either side releases the desktop grid.
- **A very long ad** shows 40 frames while it plays (the grid is still running) and the whole range, up to the 150-frame history, after Ad over. As intended.
- **Still to try before merging to `main`:** Phases 2–3 on a live stream, and Training Data mode keeping the selection after a label.

## Selection look (2026-12-12)

Selected frames used to turn yellow: the border and caption took `SELECTED_COLOR` instead of the prediction color. Yellow read as one more prediction color, and it hid the prediction of the frames you selected. Selection is now drawn the macOS way, separately from the prediction:

- a 3 px blue (`#0a84ff`) ring with a light-blue tint around the tile, and a blue check badge in the image's top-right corner, as in Photos;
- the tile's border and caption keep the prediction (or label) color;
- each grid cell grew by 10 px (`SELECTION_SPACE` on each side) so the ring has room; placeholders use a matching margin so they line up with tiles.

The caption's "✓ corrected" mark and the badge's check are the same symbol; they're in different places and look different, so I left it.

## Phase 4: instructions and a live strip (2026-12-12)

- Built as planned. The notice texts are constants (`HELD_GRID_TEXT`, `MISSED_AD_PLAYING_TEXT`, `MISSED_AD_OVER_TEXT`) so the tests check the exact wording.
- `_prediction_color(result)` is now the one rule for a frame's color, shared by `FrameThumb` and `LiveStrip`.
- **Found while checking it offscreen:**
  - The strip widened the window without end: each thumbnail raised its minimum width, which raised the window's width, which raised its capacity. It now has a horizontal size policy of `Ignored`, so it takes the window's width and never sets it.
  - Old strip thumbnails piled up as slivers. `deleteLater` waits for the event loop, so until then they stayed in the layout; they're now removed from it at once. A test feeds frames without running the event loop to catch this.
  - "Still capturing · waiting for the next frame" didn't fit; it's now "no new frames yet".
- Tests: `LiveDisplay.new_frames`; the notice text in each state; `TestLiveStrip` (reserved row, waiting, newest first, drops the oldest but counts all, empties on release, never widens the window, hidden outside Monitor). 412 tests.

### A bar that changes with each step (2026-12-12)

- Built as in the plan: the first button steps Missed ad → Ad over → Mark as ad (`_flow_button_text`, `_on_flow_button`); Wrong mute hides during a missed ad; one Esc button reads Cancel or Resume and calls `_on_escape`, which the Esc key now shares; Retrain sits at the right end and is disabled during a missed ad.
- The first Cancel/Resume gray (`#7f8c8d`) was too close to the disabled gray (`#95a5a6`), so they looked disabled next to a disabled Wrong mute. They're dark slate (`#34495e`) now.
- Tests: `TestBarSteps` checks the visible buttons and Retrain's state at each step, and that the first button, Cancel and Resume do the right thing. 419 tests.

### No missed ad while Hush has muted (2026-12-12)

- `_can_start_missed_ad()` is the one rule; `_start_missed_ad` refuses (and logs) otherwise, so the desktop button, the M key and the phone all follow it. The desktop button's tooltip says why it's off; the phone's state has `can_start_missed_ad` and its button disables.
- The old path where a start while muted left the audio alone is gone: a start always mutes now. Its phone test became "start is refused while Hush has muted".
- Tests: the button's state and tooltip, M doing nothing, re-enabling once Hush unmutes, a missed ad under way still finishing after the model mutes, and the phone state field. 424 tests. The phone page itself wasn't looked at.

## Phase 5: a longer hold after Wrong mute (2026-12-12)

- Prompted by athlete bios, where the prediction flaps: a Wrong mute's override used to end after 3 content frames, and the next 2 ad frames muted again, several times per bio. Folded into 08 rather than a new feature, since it's one rule about the Wrong mute button and 08 isn't merged.
- Built as planned: `MuteFSM.hold_unmuted(content_run)` and `HoldStats`; `WRONG_MUTE_HOLD_S` = 30 in `v2app.py`; Wrong mute calls the hold directly instead of setting `_pending_user_unmuted`, and starts it even when Hush had already unmuted.
- The FSM stays free of I/O: it keeps the stats, and `_on_frame_live` logs them when `fsm.hold` changes ("Wrong-mute hold ended by steady content after N frames (S s): longest content run …, longest ad run ignored …").
- **Not handled:** undoing a Wrong mute leaves the hold running. At worst Hush stays unmuted until 30 s of content, which is harmless; left as is.
- Tests: `TestHoldUnmuted` (8) in `test_mute_fsm.py`; a flapping bio replayed through the phone handlers never mutes; the hold length follows the interval; the end of a hold is logged. 435 tests.
- **To check on a live stream:** the log lines during and after a bio, to see whether 30 s is right.

### Override notice and Cancel override (2026-12-12)

- The notice says how many seconds of steady content are left (`MuteFSM.hold_frames_remaining` × interval). An ad prediction restarts the count; that's fine, it just says how long.
- **Cancel override** appears only during the override and calls `MuteFSM.end_hold`, which logs "ended by the user". `HoldStats.ended_by` now records how every override ended (steady content, a manual mute, the user), set by the FSM rather than guessed by the app.
- Wording follows the UI: the header says OVERRIDE, so the button and notice do too, and so do the log lines. The notice wording came from review, with "Wrong mute" capitalized to match the button.
- Tests: frames remaining and its restart on an ad, `end_hold`, `ended_by` for each way out, the notice text, the button's visibility and effect. 442 tests.

### Every override is shown (2026-12-12)

- **Bug from the sandbox:** after Wrong mute → Missed ad → Ad over (or Cancel), the header said OVERRIDE with nothing in the bar and no way out while ads were predicted. Cause: there are two kinds of unmuted override. Missed ad's mute ended the Wrong-mute override, and Ad over's unmute started the ordinary one (from a manual unmute, 3 content frames), which the bar didn't know about. Reproduced in a test before fixing.
- `MuteFSM.override_frames_remaining()` and `cancel_override()` now work for any unmuted override (replacing the hold-only versions); `override_is_muted` tells the bar which kind it is. The notice picks its text from the kind: Wrong mute, an unmute, or a manual mute (no countdown and no Cancel; it ends when you unmute).
- Missed ad stays enabled during an override, deliberately: it's the remedy for a real ad after a bio.
- Tests: `TestAnyOverride` (FSM), and `TestEveryOverrideIsShown` replays the stuck sequence, checks the manual-mute notice, and that Missed ad is available. 448 tests.

### Wrong mute only while it's current (2026-12-12)

- From the sandbox: Wrong mute was lit while Hush was LIVE and unmuted. That was by design (07 let you fix a mute after Hush unmuted on its own, until it aged out of the 5-minute history), but it left the button lit for minutes after every correct mute, and a late press now starts the 30 s override.
- Now `_fixable_mute_episode()` returns the episode only while Hush is muted or within 5 s of its own unmute (counted in frames × interval; the first frame after the episode is the unmute). The bar, the W key and the phone's `can_fix_mute` all use it.
- Not a bug the "every combination" refactor discussed earlier would catch: it was a policy question, not an inconsistency.
- Tests: available 4 s after an unmute, not 6 s after (and W then does nothing), and however long Hush stays muted. 451 tests.

## Phase 6: named states, and a bar derived from them (2026-12-12)

- `MuteFSM.mode` (`MuteMode`) replaces the `muted` / `override` / `_override_is_muted` flags; those are now read-only properties, so no caller changed except one mock in a test. `paused` became public (the app was reading `fsm._paused` in five places). `OVERRIDE_MODES`, `UNMUTED_OVERRIDES` and `MUTED_MODES` name the groups the bar and the logic care about.
- New `monitor_bar.py`: `MonitorState`, `bar_spec`, `header_status`, `can_start_missed_ad`, the bar's texts, and `plural`. `HushApp._monitor_state()` is the one place the snapshot is built; `_update_live_controls`, `_live_status_key` (header and phone) and `_can_start_missed_ad` all go through it. Removed: `_override_notice`, `_missed_ad_notice`, `_flow_button_text`, and per-button tooltips at construction.
- All 451 existing tests passed unchanged after each step, which was the safety net for "no visible change". Screenshots of seven bar states matched the previous ones.
- `test_monitor_bar.py` builds every combination (5 mute modes × 3 missed-ad steps × 7 yes/no facts = 1,920 states) and checks 11 rules; each rule loops over all states and names the first one that breaks it, so it's 11 tests, not 21,000. **Checked against the original bug:** making Cancel override appear only after a Wrong mute fails two rules, naming the "override after unmute" state.
- 474 tests.

## Phase 7: catching up after a release (2026-12-12)

- Built as planned. `new_since_freeze` and `frame_count_at_freeze` are gone: `len(new_frames(...))` and `layout_frame_count(...)` replace them and also cover the catch-up.
- `_teardown_live` stops the catch-up timer and finishes any catch-up; the timer step also finishes it if the mode has changed.
- Checked offscreen in the sandbox with a filmstrip of each step: with 6 waiting frames, one frame per 166 ms step leaves the strip's right end and lands in the grid's top row (#13 … #18), the strip's count goes 6 → 1, and the strip disappears.
- Tests: `TestCatchingUp` (8) in `test_live_display.py`; `TestCatchUpAfterRelease` (5) in `test_live_grid.py` (starts from the held grid, steps move frames from strip to grid, many frames stay within the max steps, a click mid-catch-up holds what's on screen, no catch-up when nothing is new). Tests that used to expect an instant jump now run the steps. 487 tests.

### Fades, and a strip that only drains (2026-12-12)

- Grid tiles fade in (`_fade_in_if_new`, keyed by frame id with its start time, so a fade survives the rebuild on every redraw); strip tiles that leave fade out (`LiveStrip._fade_out`, marked `LEAVING_THUMB_NAME` until deleted). The strip now reuses tiles for frames that stay, keyed by frame id rather than object identity (an `id()` can be reused after a frame is evicted).
- From review: during a catch-up, a frame arriving from the stream made the strip jump (in at the left, everything shifts right). `LiveDisplay.strip_frames` shows only what was waiting at the release; later frames go straight into the queue and land in the grid in order. The grid itself didn't move for them.
- A test caught a slip: once the drain passed the last frame waiting at release, the late frame briefly appeared in the strip. Fixed: if that frame is already in the grid, the strip is empty.
- Checked with a filmstrip at 80 ms steps: a new frame goes from faint to solid over 0.25 s while the others stay solid.
- Tests: `TestStripFrames` (2), `TestFades` (4), `TestStripTiles` (3: reuse, fade-out, a frame arriving mid-drain skips the strip and lands in its turn). 496 tests.

## Phase 8: standard selection rules, and dragging (2026-12-12)

- Built as planned. The ⌘ key arrives from Qt on macOS as the Control modifier.
- **Why tiles update in place:** the press handler used to rebuild the grid, deleting the tile that had the mouse grab, so a drag would have died on its first move. `_after_user_selection` restyles tiles instead; the grid still rebuilds for anything that changes what it shows.
- **Checked with real mouse events** in the sandbox (a press on one tile, moves delivered to it as Qt's grab does, then release): 9 frames, #13 down to #5, selected in time order across two rows; #14 and #4 not.
- Changed behavior worth knowing: in Training Data, picking scattered frames now takes ⌘-click (a plain click selects just that frame).
- Tests: `test_selection.py` rewritten for the new rules (click, ⌘-click, shift-click run and anchor, ⌘-shift, drag, a shifted list, `set_anchor`); `TestSetFrames` replaces the nearer-edge tests; missed-ad tests for shift-click, click-then-shift-click and ⌘ acting plain; `TestDragSelect` (run in time order, the pressed tile survives, off-tile moves ignored, auto-scroll, dragging a missed ad). 503 tests.

### Drags that stopped early (2026-12-12)

- From trying it: dragging often stopped partway, with no clear repro. Cause: a new frame arriving mid-drag (every 2 s; every 0.5 s in the sandbox) rebuilt the grid, even while held, deleting the pressed tile that receives the drag's mouse moves. The catch-up timer could do the same. Reproduced in a test before fixing.
- Fix: while the mouse is down on a tile (`_on_thumb_pressed` … `_on_thumb_released`), `_render_grid` defers and the release does one catch-up rebuild. Monitoring, muting, the strip and the status carry on. If a release is missed (e.g. switching apps mid-drag), the next rebuild sees the button isn't down (`_left_button_down`) and goes ahead, so the grid can't stall.
- Checked with real mouse events and a frame arriving between every move: the drag selected all 9 frames, the pressed tile lived until release, then the grid rebuilt once and the strip showed the 8 frames that arrived.
- Tests: `TestDragSurvivesNewFrames` (4); two of them fail without the fix. 507 tests.


### Selection while the ad plays: left as is (2026-12-12)

- While a missed ad is still playing, its end follows the newest frame, so any click or drag is stretched to run from the oldest selected frame through the newest: in effect it sets the start. After Ad over, selection is fully standard. Considered making clicks during the ad do nothing, or allowing only shift-click; kept as is after review, since setting the start early is useful and the reason is easy to see.

## Merged (2026-12-12)

Verified in the sandbox throughout and in some live use, then committed and fast-forwarded into `main`. Still to learn from real games: whether 30 s is the right override after a Wrong mute (see the log lines), and how often the missed-ad start guess needs moving.
