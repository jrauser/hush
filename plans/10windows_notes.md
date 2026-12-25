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

## Phase 4: Auto mute and Bulk capture (2026-12-12)

- **Frames that are saved but not labeled.** `FrameResult.saved` beside `relabeled`, and `stored` for either. `FramePipeline.save_frame` stores a temp frame without a label (source `bulk`); `relabel_frame` only sets the label on a frame that's already stored; `unrelabel_frame` clears the label of a saved frame and keeps it, and only sends an unsaved one back to temp; `delete_temp_file` skips stored frames. Labeling a bulk-captured frame adds no second row or file.
- **The session owns the switches.** `auto_mute` (a model, FSM not paused), `set_auto_mute` (off cancels a missed ad, unmutes if Hush had muted, and `MuteFSM.release()` forgets the mute so turning it back on starts fresh), `set_bulk_capture` (resets its count), `wanted_interval()` from the pure `stream_interval()`. `process_frame` now classifies while Auto mute is off, saves when Bulk capture is due, and without a model saves and shows unclassified frames.
- **"Every 7 s" alongside 2 s frames.** Requiring a full 7 s between saves drifts to every 8 s; a save is due within half a capture interval (`BULK_TOLERANCE`), so it's every 6 s. With Bulk capture alone, frames come every 7 s and each is saved.
- **The window.** Training Data mode, the mode toggle, the Pause / Bulk Capture button, the capture grid and its bar are gone. Two `QToolButton`s in the header share their `QAction`s with the new Monitor menu (⌘⇧M, ⌘⇧B), so they can't disagree; `_sync_switches` shows the session's real state. `_sync_stream` is the one place that calls `set_mode`, on switch changes, connections and settings. With no model, Bulk capture starts on. A saved frame emits `training_data_changed`, so an open Review shows it.
- **Bar and header.** `MonitorState` swapped `paused` for `auto_mute` and gained `bulk_capture`. New header statuses AUTO MUTE OFF and CAPTURING (no model, Bulk capture on); WAITING FOR EXTENSION now comes first. Missed ad and Wrong mute need Auto mute. New notices for no model (with or without Bulk capture) and Auto mute off. The every-combination tests now cover 3,840 states.
- **Phone.** The Pause button is an Auto mute switch ("Auto mute off" / "Auto mute on"), still `CMD_PAUSE`; the NOT MONITORING status (Training Data mode) is gone.
- **Found along the way:** relabeling from the zoom view in Monitor went straight to the pipeline, so Ctrl+Z couldn't undo it. It goes through the session now.
- **`--no-model`** for trying bootstrapping in the sandbox (the sandbox otherwise starts from the real active model).
- Test fixtures that install a model now turn Bulk capture off, as a launch with a model would.
- **Checked in the sandbox:** with `--no-model`, CAPTURING, the no-model notice, and frames tagged *saved* with "unlabeled" footers; with a model and both switches on, classification as usual and a labeled frame tagged *labeled*; the header switches (blue when on) and "Bulk capturing · N frames"; Auto mute off shows AUTO MUTE OFF, its notice, and disabled corrections.
- Tests: `stream_interval`, Bulk capture pacing, saved frames kept on eviction, labeling and undoing a saved frame, frames without a model, Auto mute off (classifies, never mutes, unmutes, drops a missed ad, starts fresh), `MuteFSM.release`; the switches in the header and menu, the stream following them, nothing sent while disconnected, the count, Review reloading, the phone toggling Auto mute, starting without a model; `--no-model` in the sandbox. 576 tests.

### On/off switches instead of buttons (2026-12-12)

- From review: the two header controls were plain toggle buttons, which don't read as on/off settings. They're now labeled switches like macOS System Settings: `ToggleSwitch` (new `src/hush/toggle_switch.py`, drawn with QPainter since Qt has none): a blue track with the knob right when on, gray with the knob left when off, dimmed when disabled (Auto mute without a model). Radio buttons were considered and passed over: two options per yes/no setting is more clutter.
- `ToggleSwitch.follow(action)` binds a switch to its Monitor-menu `QAction`: clicks trigger the action, and the action's `changed` signal updates the switch.
- **A slip the tests caught:** `_sync_switches` blocked the actions' signals while correcting them, which also blocked `changed`, so a switch didn't move when Hush changed the setting itself (no model, the phone). It now uses a `_syncing_switches` flag to stop the `toggled` handlers re-entering instead.
- Tests: clicking a switch flips the setting and the menu item; a switch follows the menu; the Auto mute switch is disabled without a model. Checked in a sandbox screenshot in three states. 579 tests.

### The footer says which probability it shows (2026-12-12)

- From review: "content 3%" didn't say what the 3% was (it was always P(ad), even on content frames and in Review). The footer now reads **`P(label)=X%`**, the model's probability for the label the tile shows: its prediction on an unlabeled frame, your label on a labeled one. With no probability (no model, an unscored or unlabeled frame) it shows just the label.
- Measured first: "content  P(ad)=3%" (139 px) and "neither  P(ad)=100%" (152 px) don't fit the footer's 132 px at 12 pt bold; "P(content)=97%" (120 px) and the widest, "P(neither)=100%" (125 px), do. The label word isn't repeated, since it's the class in the parentheses.
- In Review this is exactly what "Suspicious first" sorts by. `score_labeled_frames` now returns each frame's full probabilities (`(P(your label), {label: P})`) so the tile can show any class; `grid_widgets.label_probability` reads it from `FrameResult.probs` in both windows.
- **Worth knowing:** an exception inside a Qt slot aborts the whole process under PyQt6. The first test run did exactly that, on a test still mocking the old score shape (fixed). The app has no handler for this; a bug in any slot would quit Hush.
- Tests: the caption for a prediction, for your label, and in Review sorted by disagreement; the scores' shape. 581 tests.

### Errors are shown, not fatal (2026-12-12)

- Under PyQt6 an exception escaping a slot aborts the process (it happened in a test run). In the app that would quit Hush mid-game, maybe with the tab muted, leaving only a log line. From review: logs won't get read, so the error should announce itself.
- `ErrorReporter` (`src/hush/error_report.py`), installed in `main()` as `sys.excepthook`, logs the traceback and shows a non-modal "Hush hit an error" dialog with the error and the traceback under Show Details; Hush keeps running. One dialog at a time: repeats while it's open increment "…and N more since". Ctrl+C still goes to Python.
- macOS doesn't show a message box's window title, so the headline is the box's main text.
- Not covered: exceptions in other threads (the extension server, training), which don't abort the app.
- Tests: shown with its traceback, non-modal, logged, repeats update one dialog, a new dialog after closing, an error inside a Qt slot no longer aborts, Ctrl+C. Checked in a screenshot. 587 tests.

### Double-click to zoom; the zoom view's footer (2026-12-12)

- From review: double-clicking a tile opens the zoom view, in Review and in the Monitor grid alike (one behavior for tiles everywhere). `FrameThumb.double_clicked` → `TileInteraction`'s `on_double_click`; the first click of the pair has already selected the frame, so the zoom opens on it. The legends say "Z or double-click = zoom".
- The zoom view's footer was "file.jpg  [label]" in small gray text. It now matches the tiles: `caption_text()` (shared, so they can't drift apart) in 18 pt bold on the prediction's color, with the file name smaller on the right.
- Tests: double-click opens zoom on that frame in both windows; the zoom footer in Review and Monitor. Checked in a screenshot. 591 tests.

### Tiles fit 16:9 frames (2026-12-12)

- From review: the tile's image area was 140×130, nearly square, so a 16:9 frame (140×79) sat between two gray bands. It's now 16:9 (`FRAME_ASPECT`, `TILE_IMAGE_H = 79`); a frame of another shape is letterboxed. Tiles went from 168 to 117 px tall, so more rows fit. Fixed rather than measured per stream: browser video is almost always 16:9, and a fixed size keeps every tile and the grid's layout the same.

### Zoom in Review stepped only through the page (2026-12-12)

- From review: the arrow keys in Review's zoom view stopped near the end of the page. Review handed the zoom view only the current page's frames. It now gets every frame the filter shows, in sort order; as you step, `_on_zoom_navigate` turns the grid to that frame's page and selects it, so closing the zoom leaves you there.
- Also reported: it stopped *before* the page's last frame. Not reproduced: driving the real zoom view with → reaches the last frame. Possibly a partly hidden bottom row, or a label key (which drops the frame from the zoom's list). Waiting to hear whether it still happens.
- Tests: zoom gets every page, starting on the right frame; the grid follows to another page. 593 tests.

### Review's bar restyled (2026-12-12)

- From review: the dropdowns were cramped, macOS's native combo boxes keep a fixed height that the app's 14 pt font overflows. The whole bar is now one stylesheet (`BAR_STYLE`): rounded white dropdowns, search field and Prev/Next buttons with room for 14 pt text, quieter labels, even gaps between the groups, and "Page 1 of 40". A styled `QComboBox` loses its native arrow, so a small chevron SVG ships in `src/hush/assets/`.
- Search filters as you type, and the field's own clear button replaced the separate ✕ button.
- Tests: search as you type and clearing; the page indicator. Checked in screenshots (the bar, and a dropdown's list). 594 tests.

