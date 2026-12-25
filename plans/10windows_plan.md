# Windows — Plan

---

## Overview

Untangle monitoring, bulk capture and reviewing (see `10windows_sketch.md`):

- **The main window owns the frames from the extension.** Its header has two switches, **Auto mute** and **Bulk capture**, in place of the "Live Monitoring | Training Data" toggle and the Pause / Bulk Capture button.
- **A Review window** does everything Training Data mode does today except capturing. It works from the database alone, so it can be open during a game.
- **Menus** replace the Models and Settings buttons.

No database schema change; settings keep their keys. `v2app.py` (2,700 lines) loses the whole Training Data mode, about 500 lines, to the new window.

---

## How it fits together today

- `HushApp._mode` is `MODE_LIVE` or `MODE_BULK`. `_switch_to_bulk` tears monitoring down (`_teardown_live`: unmute, drop history and temp files, discard the pipeline); `_switch_to_live` builds a fresh pipeline.
- `_on_frame_received` sends a frame to `_on_frame_live` (classify, FSM, history, grid) or `_on_frame_bulk` (save to `screenshots/` and the DB, show in a capture grid).
- The header's action button means Pause / Resume in Monitor and Start / Stop Bulk Capture in Training Data. The extension streams when Monitor is active, or when bulk capturing, at that mode's interval.
- Training Data's browsing (filter, search, sort with "Suspicious first", paging, labeling, delete, undo stack, zoom) shares the main window's grid, scroll area, selection manager and keys.
- With no model, the app opens in Training Data.

---

## Phase 1 — Shared grid widgets, and a readable tile footer

- **First, a refactor with no visible change,** so the Review window can use the tiles without importing the main window. New `src/hush/grid_widgets.py`: `FrameThumb`, `PlaceholderThumb`, `ZoomWindow`, `_thumbnail`, `_fade`, `_prediction_color`, and the tile, color and selection constants. `v2app.py` imports them. `LiveStrip` stays in `v2app.py`; only the main window uses it. The existing suite is the safety net.
- **Then a bigger footer, and a status tag.** The caption under each frame was 9 pt, too small to read at a glance. It's now 12 pt bold in a fixed 26 px strip: the label and P(ad) ("content 3%"). A **status tag** says what Hush has stored: **labeled** for a frame you labeled (replacing the tiny ✓ in the caption, which also clashed with the selection check), and **saved** for a frame Bulk capture stored (Phase 4). It sits in the image's top-left corner, opposite the selection check; there isn't room for it in the footer beside the text (see the notes). Frames Hush hasn't stored have no tag.
- Checked with screenshots in the sandbox before moving on. Tests: the tag for labeled and plain frames.

## Phase 2 — The Review window and the menus

- **New `src/hush/review_window.py`, `ReviewWindow(QMainWindow)`**, built from Training Data's browsing code: the filter / search / sort bar, paging, its own grid and `SelectionManager`, label keys (A/C/N/X), delete (D), its undo stack (Ctrl+Z), zoom (Z) and the score cache for "Suspicious first". It takes the `LabelStore`, the DB path and the active model path; it never touches the extension.
- **Keeping it current.** `HushApp` gets a `training_data_changed` signal, emitted whenever it writes frames or labels (corrections, undo, bulk capture). An open Review window reloads on it, keeping its selection and page, as Training Data already does after a relabel (`_apply_bulk_filter(clear_selection=False)` and `retain`). It also reloads when the active model changes, which clears the score cache.
- **One Review window.** The menu item opens it, or raises it if it's open. Closing it just hides it.
- **Menus.**
  - **Hush:** Settings… (⌘,), as today.
  - **Window:** Monitor (⌘1), Review (⌘2), Models (⌘3).
  - The Models and Settings buttons leave the header.
- **Models is a window too, not a modal dialog** (from review). It used to block the main window while open. Now it's one non-modal window, refreshed when shown and when the active model changes elsewhere (Retrain, Settings); "Use This Model" leaves it open. **Train Model stays modal**, though: Qt can't make a dialog modal to the Models window alone (blocking a parent also blocks the parent's parent, the main window), and a non-modal Train would need guarding against Train and Retrain running at once. Retrain is already the path that doesn't block.
- **Training Data mode stays for now,** for capturing only, so the app works at every step; its browsing now lives in Review. Phase 4 removes it.
- Tests: new `test_review_window.py`, mostly the Training Data tests moved over (filter pruning the selection, relabel, delete, undo, score sort, paging); the menu items open the windows; a relabel in the main window reloads an open Review.

## Phase 3 — A monitor session without Qt

`HushApp` is a `QMainWindow`, but much of it isn't about windows: the frame history, the pipeline, the pending manual mute and unmute flags, and the corrections (Wrong mute, the missed-ad lifecycle, the override after a Wrong mute, undo, retrain). That's the same logic whether the desktop or the phone drives it. The cost shows in the tests: `test_remote_commands.py`'s `FakeApp` borrows 20 `HushApp` methods and stubs a dozen attributes, and it has needed patching at almost every change to corrections. The pending-mute flags, kept in step by hand in 22 places, are where the subtle ordering bugs have lived.

Phase 4 rewrites exactly this area (frame handling with and without a model, bulk saving, the stream), so it's done first, with no visible change:

- **New `src/hush/monitor_session.py`, `MonitorSession`** owns the pipeline, the history and frame count, the pending manual mute / unmute, the last correction, the corrected mute id, the missed ad and whether it muted, and the actions: process a frame, fix a wrong mute, start / end / nudge / mark / cancel a missed ad, undo, cancel the override, relabel a frame by id. It mutes and unmutes through an `audio` object it's given (the extension server, or the sandbox's source; a mock in tests), which is simpler than returning instructions for `HushApp` to carry out.
- **`HushApp` keeps** the widgets, the selection, the grid and holding it still, retrain's worker thread, and turning session results into extension calls and redraws. `_run_correction` stays the one door for desktop and phone actions.
- **The phone's commands call the session.** `FakeApp` goes; the correction tests build a `MonitorSession` with the fake pipeline and test it directly. The desktop-specific parts stay in `test_live_grid.py`.
- The existing suite is the safety net; the logic moves, it doesn't change.

## Phase 4 — Auto mute and Bulk capture

### The switches

- **Auto mute** (on / off): whether the FSM acts. Off pauses the FSM (`MuteFSM.pause`). Unavailable until a model is loaded. On at launch when there's a model.
- **Bulk capture** (on / off): whether frames are saved for labeling, one every `bulk_interval` seconds (the existing setting, 7 by default). On at launch when there's no model, off otherwise. Not remembered across launches.
- Both are toggle buttons in the header where the action button was, and checkable items in a new **Monitor** menu: Auto mute (⌘⇧M), Bulk capture (⌘⇧B). The menu items and buttons are one `QAction` each, so they can't disagree.
- While Bulk capture is on, the header says so: "Bulk capturing · 312 frames" (frames saved since it was turned on).

### One owner of the stream

- **`_sync_stream()`** is the one place that tells the extension what to do (the decision itself a pure function in `monitor_session.py`, tested over every combination), called on every switch change, connection, settings change and model load. Streaming if either switch is on: Auto mute alone at `interval` (2 s), Bulk capture alone at `bulk_interval` (7 s), both at the faster of the two. Otherwise idle.
- **`_on_frame_received`** no longer branches on a mode:
  - **With a model:** classify as today (the FSM ignores the frame while Auto mute is off), add to history, show in the grid. If Bulk capture is on and `bulk_interval` has passed since the last save, save this frame.
  - **Without a model:** only Bulk capture can be on. Save the frame and show it in the grid with no prediction (gray border, "unlabeled").
- **`--no-model`** starts without loading a model (ignoring the saved active model too), as on a first run. With `--sandbox` it's how to try bootstrapping without your real model.
- **Saved frames are marked.** A frame Bulk capture stored shows the **saved** tag on its image (Phase 1), so it's clear what's being collected; labeling it turns the tag to **labeled**.
- **Saving a frame that's also in the live history.** Today a live frame is a temp file until you label it; `relabel_frame` then moves it to `screenshots/` and adds a DB row. A bulk-captured frame needs to be stored without a label, and a later label must reuse that row, not add a second copy. So `FrameResult` gets `saved: bool` (persisted, label or not) beside `relabeled` (has a user label), and `FramePipeline` gets `save_frame(result)`: move to `screenshots/`, add the row, no label. `relabel_frame` then only sets the label on a saved frame; `unrelabel_frame` clears the label of a bulk-captured frame instead of deleting it; `delete_temp_file` skips saved frames.
- **Auto mute off while Hush has muted unmutes the tab,** the way switching to Training Data does today, so turning it off never leaves the sound off with nothing in charge.
- **Training Data mode goes:** `_mode`, `MODE_BULK`, `_switch_to_bulk` / `_switch_to_live`, the action button, the bulk controls bar (its interval spinner too; the interval is in Settings), the capture grid and `_bulk_capture_items`. Choosing a different model no longer tears monitoring down; `_install_model` already swaps a classifier in place when the extractor matches, and rebuilds when it doesn't.

### The bar and header

- `MonitorState` gains `auto_mute` and `bulk_capture`, so the rules stay in `monitor_bar.py` and its every-combination tests:
  - The header's PAUSED becomes **AUTO MUTE OFF**.
  - With Auto mute off, Missed ad and Wrong mute are disabled, with a notice saying why ("Auto mute is off"). They act on the mute, and the FSM ignores mutes while paused. Labeling selected frames still works, and so does Retrain.
  - With no model, the bar says "No model yet · Bulk capture is saving frames to label in Review".
- New rules for the every-combination test: corrections are enabled only with Auto mute on; with no model, no correction is enabled.

### The phone

- The page's Pause button becomes an Auto mute switch ("Auto mute: on / off"), using the same `CMD_PAUSE`. The status that read NOT MONITORING (shown in Training Data mode) goes; AUTO MUTE OFF takes PAUSED's place.

### Tests

- `_sync_stream`: every combination of switches, model and connection gives the right extension mode and interval.
- Frames: classified and shown with Auto mute off; saved every `bulk_interval` with both on; saved and shown without a model.
- `save_frame` / `relabel_frame` / `unrelabel_frame` / `delete_temp_file` with `saved`: labeling a bulk-captured frame adds no second row or file; undo clears its label and keeps the frame.
- The footer tag: saved, then labeled after a label, back to saved after undo.
- Auto mute off while muted unmutes; the header and phone status.
- The sandbox isolation test still writes nothing outside the sandbox with Bulk capture on.

## Phase 5 — Docs and cleanup

- README: Getting Started (collect frames with Bulk capture, label them in Review), the Monitor section (the two switches, the menus), CLI unchanged.
- Remove what Phase 4 leaves unused; STATUS and notes.

---

## Implementation order

1. Phase 1 (refactor, then the footer), checked with sandbox screenshots.
2. Phase 2 (Review and menus), then try it in the sandbox: browse and label while frames keep arriving.
3. Phase 3 (monitor session; the suite is the safety net).
4. Phase 4 (switches), then try it in the sandbox (no-model bootstrapping needs a sandbox without a model) and on a live stream.
5. Phase 5, then merge.

---

## Decisions (resolved at review)

1. **With Auto mute off, frames that come through the pipeline are shown,** classified as usual. With Bulk capture on, the saved ones are marked (the **saved** tag), and the whole footer gets bigger while we're at it (Phase 1).
2. **Turning Auto mute off unmutes the tab** if Hush had muted it.
3. **Missed ad and Wrong mute need Auto mute on.** The one argument for leaving Missed ad on was as a labeling helper while teaching Hush something new: M would gather an ad's frames. But it also mutes, which is what Auto mute off asked Hush not to do, and drag-to-select then A does the same job. Wrong mute has nothing to fix with Auto mute off. Labeling selected frames still works.
4. **Shortcuts:** ⌘1 / ⌘2 / ⌘3 for Monitor, Review, Models; ⌘⇧M and ⌘⇧B for Auto mute and Bulk capture (⌘M is macOS's Minimize).

## Considered and dropped

- **Keeping the main grid in step with edits made in Review.** If you relabel or delete a frame in Review that's also in the main window's grid (a bulk-captured frame from the last few minutes), the main grid's tile won't change until the frame ages out of the history; a deleted one shows "[missing]". It's a rare case with no harm to the data, so it's left alone.

## Course corrections

All 2026-12-12, from John trying each phase, unless noted. (Before this section existed, some of them were written straight into the phases above: the status tag's place, Models as a window, `--no-model`.)

- **The switches are drawn as on/off switches**, not toggle buttons, which didn't read as settings.
- **The footer reads `P(label)=X%`**, the probability of the label shown, not P(ad). "content 3%" didn't say what the 3% was.
- **Tiles are 16:9**, so frames fill them and more rows fit.
- **Double-click zooms**, in both windows. Review's zoom steps through every page rather than only the current one, and its footer matches the tiles'.
- **Unexpected errors open a dialog and Hush keeps running** (`error_report.py`). Not in the plan: a test run showed that PyQt6 aborts the process on an exception in a slot.
- **Review's bar was restyled**, with search as you type.
- **Loading a model (Phase 5, 2026-12-25).** Phase 4 said `_sync_stream` runs on a model load, but it didn't, so after training a first model the Auto mute switch stayed disabled and frames kept coming every 7 s. Fixed, along with Auto mute turning itself back on when a new model needed a rebuilt pipeline.
