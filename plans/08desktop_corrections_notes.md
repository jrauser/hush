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
