# Windows — Notes

## Phase 1: shared grid widgets, and a readable footer (2026-12-12)

- **The move.** `FrameThumb`, `PlaceholderThumb`, `ZoomWindow`, the thumbnail cache, the fade helper, the prediction color and the tile, color and selection constants are now in `src/hush/grid_widgets.py`. Helpers that cross modules lost their leading underscore (`thumbnail`, `fade`, `prediction_color`). `LiveStrip` stays in `v2app.py`. The suite passed unchanged (507); `v2app.py` went from 2,729 to 2,411 lines.
- **The footer** is 12 pt bold in a fixed 26 px strip, showing the label and P(ad). The tile's height is now spelled out (`TILE_IMAGE_H + CAPTION_H + TILE_CHROME`), and stays 168 px.
- **The status tag moved onto the image.** The plan put it in the footer beside the text, but measured at 12 pt, "content 95%" plus a tag needs about 175 px and the footer has 142. Only short labels like "ad" fit. Rather than shrink the text, the tag is a dark pill in the image's top-left corner, opposite the selection check at top-right.
- The tag shows wherever a frame is labeled, so in Training Data (and later Review) every labeled frame has it, as every labeled frame had the ✓ before. If it's noise there, Review can turn it off.
- Checked with sandbox screenshots: labeled frames show the tag, the selected frame shows its check, and the footers read at a glance.
- Tests: the tag for labeled and unstored frames, and the footer's font size. 510 tests.

## Phase 2: the Review window and the menus (2026-12-12)

- **`ReviewWindow`** (`src/hush/review_window.py`) took Training Data's browsing: filter, search (Enter runs it; the Go button is gone), Suspicious first, paging, labeling, delete, its own undo stack, zoom. One instance, opened from Window → Review (⌘2) or brought forward if open. It reloads when shown, and when the main window emits `training_data_changed` (after a correction, a live relabel, or a bulk-captured frame), keeping its selection and page. A new active model reaches it through `set_model_path`, which clears its score cache.
- **`TileInteraction`** in `grid_widgets.py`: the click, shift-click, ⌘-click and drag handling, auto-scroll, and holding off rebuilds while a drag needs its tile, shared by the Monitor grid and Review. `show_selection` restyles tiles in place. Moving it out of `HushApp` was cheaper than copying ~80 lines into the new window.
- **Menus.** Hush → Settings… (⌘,; macOS moves it into the app menu). Window → Monitor (⌘1), Review (⌘2), Models (⌘3). The Models and Settings buttons left the header.
- **Training Data mode now only captures.** Its bar keeps the interval and a hint pointing to Review; labeling, delete and paging there are gone (Review does them). Phase 4 removes the mode.
- **No status tag in Review.** The first screenshot showed "labeled" on every tile, which says nothing where every frame is stored and the caption already shows the label. `FrameThumb(show_status=False)` there; the Monitor grid keeps it.
- Test changes: the phone tests' `FakeApp` needed a `training_data_changed` stub, more of what Phase 3 removes. The sandbox isolation test now deletes a frame through Review. A fixture artifact: the fake pipeline has its own database, so the Review hookup test shares it explicitly, as the real app does.
- Tests: `test_review_window.py` (21: browsing, filters, search, pages, missing files, labeling, filter pruning, undo, delete, drag, in-place selection, Suspicious first, model changes, reload keeping the selection, no status tag); `TestReviewHookup` (5: menus, one window, reload after a Monitor relabel, the active model). 530 tests.

### Models as a window (2026-12-12)

- From review: the Models dialog was modal (`exec()`), blocking the main window and Review. It's now one non-modal window: `HushApp._open_model_browser` creates it once and brings it forward; it reloads its list on show and on `set_active_model` (called from `_load_model`, so Retrain and Settings changes show up), keeping the selected row. "Use This Model" no longer closes it.
- Train Model stays application-modal. A dialog modal to Models alone isn't possible in Qt (window-modal blocks the parent's whole ancestry, which includes the main window), and a non-modal Train would need a guard against running alongside Retrain. Retrain covers training without blocking.
- Tests: Use This Model keeps the window open and marks the model; a change elsewhere moves the mark and keeps the selection; one window, not modal, main window still enabled. `TestTrainingRuns._record_run` became a static method so the new fixture can use it. 533 tests.

## Phase 3: a monitor session without Qt (2026-12-12)

- **`MonitorSession`** (`src/hush/monitor_session.py`, 290 lines) owns the pipeline, history and frame count, the pending manual mute and unmute, the last correction, the missed ad and whether it muted, and the actions: `process_frame` (returns the frame and any that aged out, so the window can fix its selection and held grid), `manual_mute_changed`, `connection_lost`, `relabel_frames`, `relabel_frame_by_id`, `undo_correction`, `fix_wrong_mute`, `cancel_override`, the missed-ad lifecycle, and `reset`. `WRONG_MUTE_HOLD_S` and `WRONG_MUTE_GRACE_S` moved with it. It mutes through an injected `audio` (the server or the sandbox source), not by returning instructions: simpler, and a mock in tests.
- **`HushApp`** keeps the widgets, selection, held grid and redraws, Pause, Retrain's worker, and `_run_correction`, now dispatching to session methods. `v2app.py` went from 2,411 lines (after Phase 1) to 1,789.
- `can_start_missed_ad` stays one rule: the session builds a `MonitorState` from its own facts and asks `monitor_bar`.
- **Tests.** `FakeApp` is gone. `test_monitor_session.py` (34) tests the session directly; its frames now really consume the pending manual mute (the fake fed the pipeline directly and the tests faked the consumption by hand). `test_remote_commands.py` keeps dispatch, retrain and the model summary on a real `HushApp`. `test_model_install.py`'s stand-in holds a real session; teardown details moved to the session's tests.
- **Checked in the sandbox** by reading the bar through a whole flow (Wrong mute → override with countdown → Cancel override; Missed ad → Ad over → Mark as ad, 7 frames labeled → the override after an unmute): the same as before.

### Also in this round

- **Header text.** The line beside the status (last prediction and streaks) went from 11 pt to 15 pt (`HEADER_INFO_FONT_PT`).
- **A faded-in tile didn't scroll** with the rest of the grid. A widget that keeps a `QGraphicsOpacityEffect` isn't moved properly when its scroll area scrolls, and a tile kept its effect (at full opacity) until the next redraw. `fade` now removes the effect when a fade-in finishes (guarded with `sip.isdeleted`, since a redraw may have replaced the tile). An offscreen grab can't show the glitch (it repaints everything); a test checks the effect is gone after the fade. 545 tests.
