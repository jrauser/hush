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
