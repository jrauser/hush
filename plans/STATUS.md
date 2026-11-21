# Hush — Status

## Where things stand

Shipped through feature 06. The working system is the v2 Chrome extension + PyQt6 desktop app, with in-app training, a model browser, score sort for finding labeling errors, and a double-clickable `Hush.app` launcher on macOS. See `README.md` for how to use it.

Feature 07, the phone remote, is in progress. Phase 1 is done: choosing a model with the same feature extractor now swaps only the classifier, so the mute state, history and temp frames survive a mid-game model change. Phase 1 is merged to `main`. Phases 2–4 are done on the `phone-remote` branch: an opt-in phone page with Wrong mute, Missed ad (bracket, nudge, mark), Retrain with a hot-swap, Undo, tap-to-view-and-relabel and Pause. Merging to `main` waits on the verification item below.

## Feature index

| # | Feature | Sketch | Plan | Notes |
|---|---|---|---|---|
| 01 | Core v1 scripts (capture, label, train, monitor) | `01core_sketch.md` | `01core_plan.md` | `01core_notes.md` |
| 02 | Modernize: Python 3.13, `src/` layout, features in SQLite (v1.1) | — | `02modernize_plan.md` | `02modernize_notes.md` |
| 03 | Chrome extension + PyQt6 app (v2.0) | `03extension_sketch.md` | `03extension_plan.md` | `03extension_notes.md` |
| 04 | Bulk capture, in-app training, model browser, CLIP (v2.1) | covered by `03extension_sketch.md` | `04training_ui_plan.md` | `04training_ui_notes.md` |
| 05 | Fish for labeling errors: score sort (v2.2) | — | `05label_errors_plan.md` | `05label_errors_notes.md` |
| 06 | `Hush.app` macOS launcher | — | — | `06macos_app_notes.md` |
| 07 | Phone remote: fix wrong mutes and missed ads from a phone | `07phone_remote_sketch.md` | `07phone_remote_plan.md` | `07phone_remote_notes.md` |
| 08 | Desktop corrections: Wrong mute, Missed ad and Retrain in the desktop Monitor mode | `08desktop_corrections_sketch.md` (draft) | — | — |

Features 01–02 (the v1 scripts) were deleted in `459e4e6`. Their docs are kept for history.

Files numbered `99` are parked ideas (sketches only). One gets the next feature number if it's picked up. Current: `99starter_model_sketch.md`.

## Where things are

- `extension/`: Chrome extension. `offscreen.js` captures frames from the enabled tab and POSTs them; `background.js` holds the WebSocket and mutes/unmutes the tab.
- `src/hush/v2app.py`: the desktop app (`python -m hush.v2app`). Has two modes: Training Data (bulk capture and labeling) and Monitor (live).
- `src/hush/server.py`: `HushServer`, FastAPI on `127.0.0.1:9099` (`POST /frame`, `/ws`).
- `src/hush/frame_pipeline.py`: classifies a frame with CLIP features + GBM, then feeds the mute FSM. Also relabels live frames and undoes those relabels (`relabel_frames`, `undo_correction`).
- `src/hush/corrections.py`: pure logic for correcting the monitor. Finds the frames behind the last mute, and guesses where a missed ad started.
- `src/hush/remote_server.py`, `remote_page.html`: the phone remote, a separate opt-in FastAPI server on the LAN. Turn it on with Settings → Phone remote (off by default; default port 5150; takes effect immediately) or `--remote-port`.
- `src/hush/mute_fsm.py`: the mute state machine (pure logic).
- `src/hush/train.py`, `train_worker.py`, `train_dialog.py`, `model_browser.py`: training and model management. `TrainWorker` runs training off the GUI thread for both the Train dialog and the phone's Retrain.
- `src/hush/label_store.py`: SQLite layer over `hush.db` (frames, labels, cached features, training runs, settings).
- `screenshots/`: labeled frames. `models/`: trained bundles. Both are gitignored.
- `macos/`: `Hush.app` launcher source and build script.

## Decisions

- **Labels:** `ad` (mute), `content` (unmute), `neither` (hold the current state; mainly blank screens), and `ignore` (excluded from training).
- **Classifier:** CLIP ViT-B/32 image features feed a `HistGradientBoostingClassifier` with balanced class weights and 5-fold CV. CLIP beat ResNet-50 (see `04training_ui_notes.md`).
- **Muting:** a streak-based FSM. It mutes after `mute_delay` (2) consecutive `ad` frames and unmutes after `unmute_delay` (3) consecutive `content` frames; `neither` resets both streaks. A manual unmute suspends auto-muting until a content run; a manual mute holds until you unmute.
- **Frame storage in Monitor mode:** frames live in a temp dir while in the rolling history and are deleted when they age out. Only frames you relabel are moved to `screenshots/` and written to the DB.
- **Process model:** one process. The Qt main (GUI) thread owns all app state. `HushServer` runs uvicorn on a background thread with its own asyncio loop. The server hands frames to the GUI thread through Qt signals (`SignalBridge`), and the GUI sends commands back with `asyncio.run_coroutine_threadsafe`.
- **Network exposure:** `HushServer` binds to `127.0.0.1` only, so nothing off the machine can post frames or drive the extension. The phone remote is a separate server, off by default. When on, it listens on the LAN with no authentication, and it can only relabel, undo and pause, never send frames or drive the extension directly.

## Open items

- **Choosing a model in Settings doesn't load it until restart (suspected, not checked in the app).** `SettingsDialog._on_accept` saves the settings before emitting `settings_changed`. So `HushApp._apply_settings` compares the new model with the value that was just saved, always finds them equal, and never loads the model. The Models button is unaffected.
- **Finish verifying the phone remote before merging `phone-remote`.** Already confirmed in the real app:
  - the phone page and the tap-to-view frame viewer;
  - the Settings checkbox with its port field;
  - **Wrong mute** during a real false mute;
  - the **Missed ad** flow (mute, bracket, Mark);
  - **Retrain** from the phone;
  - Pause/Resume from the phone;
  - desktop live relabeling with A/C/N/X.

  Still to check:
  - Undo after a real Wrong mute or Mark.
  - Turning the remote off in Settings: the page should stop responding.
  - The Train dialog on the desktop still works (its worker moved to `train_worker.py`).
  - How good the Missed ad start guess is. This isn't a merge blocker; it's for tuning later. See the log line `Missed ad marked: … moved N frames`.
- **SQLite connections are never closed explicitly.** `LabelStore` has no `close()`. `train.py`, `model_browser.py`, `train_dialog.py` and `settings_dialog.py` each open their own connection and rely on garbage collection to close it. That causes an intermittent `ResourceWarning` in the test suite.
