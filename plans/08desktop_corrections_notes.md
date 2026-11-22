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
