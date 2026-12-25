# Hush — Status

## Where things stand

Shipped: features 01–09. The working system is the v2 Chrome extension + PyQt6 desktop app, with:

- in-app training and a model browser;
- score sort for finding labeling errors;
- a double-clickable `Hush.app` launcher on macOS;
- an opt-in phone remote. Wrong mute, Missed ad (bracket, nudge, mark), Retrain with a hot-swap, Undo, tap-to-view-and-relabel and Pause all work from a phone on the same Wi-Fi;
- a sandbox mode (`--sandbox`) for trying the UI on synthetic frames with a forced prediction, writing only to `/tmp/hush_sandbox_*`.
- the same corrections in the desktop's Monitor mode: a controls bar whose buttons follow each step (Wrong mute, Missed ad → Ad over → Mark as ad, Cancel, Retrain), a missed ad bracketed as an ordinary selection, a longer override after a Wrong mute for athlete bios, a grid that holds still while frames are selected with a strip of incoming frames, and standard Mac selection with drag-to-select.

See `README.md` for how to use it.

Feature 08 was merged into `main` on 2026-12-12 after sandbox testing and some live use. Next: feature 10 (`10windows_plan.md`, in progress on the `windows` branch) splits the app's modes into a main window with Auto mute and Bulk capture switches, a separate Review window, and menus; then tools for finding mislabeled training data.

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
| 08 | Desktop corrections: Wrong mute, Missed ad and Retrain in the desktop Monitor mode | `08desktop_corrections_sketch.md` | `08desktop_corrections_plan.md` | `08desktop_corrections_notes.md` |
| 09 | Sandbox: synthetic frames and throwaway storage for testing the UI | `09sandbox_sketch.md` | `09sandbox_plan.md` | `09sandbox_notes.md` |
| 10 | Windows: Auto mute and Bulk capture switches in the main window, a separate Review window, menus (in progress, Phases 1–4 of 5 built; branch `windows`) | `10windows_sketch.md` | `10windows_plan.md` | `10windows_notes.md` |

Features 01–02 (the v1 scripts) were deleted in `459e4e6`. Their docs are kept for history.

Files numbered `99` are parked ideas (sketches only). One gets the next feature number if it's picked up. Current: `99starter_model_sketch.md`, `99upstream_clip_sketch.md`.

## Where things are

- `extension/`: Chrome extension. `offscreen.js` captures frames from the enabled tab and POSTs them; `background.js` holds the WebSocket and mutes/unmutes the tab.
- `src/hush/v2app.py`: the desktop app (`python -m hush.v2app`). Has two modes: Training Data (bulk capture and labeling) and Monitor (live).
- `src/hush/server.py`: `HushServer`, FastAPI on `127.0.0.1:9099` (`POST /frame`, `/ws`).
- `src/hush/frame_pipeline.py`: classifies a frame with CLIP features + GBM, then feeds the mute FSM. Also relabels live frames and undoes those relabels (`relabel_frames`, `undo_correction`).
- `src/hush/live_display.py`: which frames the desktop's live grid shows, and holding them still while frames are selected.
- `src/hush/corrections.py`: pure logic for correcting the monitor. Finds the frames behind the last mute, and guesses where a missed ad started.
- `src/hush/remote_server.py`, `remote_page.html`: the phone remote, a separate opt-in FastAPI server on the LAN. Turn it on with Settings → Phone remote (off by default; default port 5150; takes effect immediately) or `--remote-port`.
- `src/hush/mute_fsm.py`: the mute state machine (pure logic); its state is one `MuteMode`.
- `src/hush/grid_widgets.py`: frame tiles (with the status tag), placeholders, the zoom view and the thumbnail cache, shared by the Monitor grid and (soon) the Review window.
- `src/hush/error_report.py`: unexpected errors open a dialog (with the traceback) instead of quitting Hush.
- `src/hush/monitor_session.py`: monitoring and corrections without Qt (pipeline, history, Wrong mute, the missed ad, undo), driven by both the desktop and the phone.
- `src/hush/monitor_bar.py`: what the Monitor bar and header show, as pure functions of a `MonitorState` snapshot. `tests/test_monitor_bar.py` checks rules over every combination of states.
- `src/hush/sandbox.py`: sandbox mode (`--sandbox`). `SyntheticSource` stands in for `HushServer` and makes frames on a timer (frame number plus an emoji for the true label); `SandboxPaths` and `check_sandbox_paths` keep every write inside `/tmp/hush_sandbox_*`.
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
- **Tune the override after Wrong mute.** Each one logs `Wrong-mute override ended by … after N frames (S s): longest content run …, longest ad run ignored …`. After a few games with athlete bios, check whether `WRONG_MUTE_HOLD_S` (30 s) is too short or too long.
- **Tune the Missed ad start guess.** Each Mark logs `Missed ad marked: N frames; start guess=…, moved ±K frames`. Once there are enough of those lines, check how often the change-point guess lands within a frame or two of where the start ends up, and adjust `CHANGE_POINT_MAX_RATIO` in `corrections.py` if needed.
- **Trained models only load with the scikit-learn version that trained them.** They're pickled, and `pyproject.toml` allows any `scikit-learn>=1.3`. A 1.8.0 model fails under 1.9.1 with `No module named '_loss'`, so an upgrade (for example, `uv run` re-syncing `.venv`) breaks every existing model. Options: pin scikit-learn, record the version in the bundle and warn on mismatch, or save models in a version-independent form.
- **SQLite connections are never closed explicitly.** `LabelStore` has no `close()`. `train.py`, `model_browser.py`, `train_dialog.py` and `settings_dialog.py` each open their own connection and rely on garbage collection to close it. That causes an intermittent `ResourceWarning` in the test suite.
