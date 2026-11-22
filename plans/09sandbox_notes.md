# Sandbox — Notes

## Phase 1: throwaway storage and synthetic frames (2026-11-21)

- **`src/hush/sandbox.py`** holds all of it:
  - `SandboxPaths.create()` makes `/tmp/hush_sandbox_*` with `screenshots/` and `models/` inside;
  - `check_sandbox_paths(root, paths)` is the guard;
  - `SandboxControls` (truth, predicted);
  - `render_frame`;
  - `SyntheticSource`.
- **`SyntheticSource` mirrors `HushServer`'s interface**, so `HushApp` uses it unchanged: `start`, `stop`, `set_mode`, `mute`, `unmute`, `extension`, `on_frame`, `on_connection_change`.
  - `start()` reports a connection, just as the extension does on connect. That's what makes `_on_connection_changed` start capturing in Monitor mode. Without it, nothing calls `set_mode("active")` at startup.
  - Frames are delivered through the same `SignalBridge` signal as real frames. The timer runs on the GUI thread, so the signal is a direct call, and a frame's text and its forced prediction are read in the same tick.
- **The override** is `FramePipeline.prediction_override`, a callable returning a label or `None`. The forced probabilities are `OVERRIDE_CONFIDENCE` (0.95) for the label and the rest split evenly, so a forced frame is never "uncertain". The extractor and classifier still run.
- **`models_dir` is threaded through explicitly:**
  - `train.default_model_path(models_dir)`;
  - `TrainDialog`, `ModelBrowser` and `SettingsDialog` take a `models_dir`, which is required, not defaulted. A caller that forgets to pass it fails loudly instead of quietly writing to the real `models/`.
  - The app's Retrain now passes `model_out` too. Before, it relied on `train_model`'s cwd-relative default.
- **`label_store.read_setting`** opens the database through a `file:…?mode=ro` URI, built with `Path.as_uri()` so odd characters in the path are escaped.
- **A guard the plan didn't list.** Settings has a screenshot folder field. In the sandbox, a folder outside the sandbox is ignored with a warning (`HushApp._set_screenshot_dir`), so Settings can't be used to escape.
- **`enter_sandbox(args)` in `v2app.py`:**
  1. reads the real active model;
  2. rewrites the three paths;
  3. checks them, exiting before any window opens if the check fails;
  4. logs the paths with `SANDBOX:` at WARNING level so they stand out.

  `HushApp` sees `args.sandbox_dir`, which is `None` outside the sandbox. `models_dir` and `sandbox_dir` are argparse defaults, not CLI flags.
- **Pillow's minimum is now 10.1**, for `ImageFont.load_default(size=…)`.
- **Frame text is as big as fits.** A fixed 44 px was too small in the grid's thumbnails. `_frame_font()` now picks the largest size (74 px) at which the widest possible line, "predicted: neither", fits the 640×360 frame. The result is cached.

### Tests

- **`test_sandbox.py`** covers the directory, the path guard and the synthetic source.
  - The path guard rejects: a root outside the parent; a root without the prefix; a path outside the root; `..`; a symlink; and a sibling such as `<root>_evil`, whose name merely starts with the root's.
  - These tests point `SANDBOX_PARENT` at `tmp_path`, apart from one that checks the real `/tmp` and removes what it made.
- **`test_sandbox_app.py`** covers `enter_sandbox`, the app wiring, and the isolation test.
  - The isolation test runs from inside the fake production directory, so a write to a cwd-relative default (`models/`, `hush.db`) would land where the snapshot sees it.
  - I checked it by breaking the code on purpose:
    - dropping `model_out` from Retrain fails the test;
    - leaving `args.db` on the real database fails the snapshot comparison;
    - removing the screenshot-folder guard fails its test.
- **Also:**
  - `read_setting` (including that it leaves the file's bytes and mtime unchanged and creates no files);
  - the override (forces the label, still runs the extractor, drives the FSM, survives `swap_classifier`);
  - `default_model_path(models_dir)`;
  - Retrain's `model_out`.
- The suite went from 299 to 338 tests in Phase 1.

### Tried for real (headless)

`QT_QPA_PLATFORM=offscreen python -m hush.v2app --sandbox` against the real install:

- it logged the sandbox paths;
- it loaded the real active model;
- it classified synthetic frames as `content` at P(ad) 2.5%, the forced value;
- `hush.db`'s mtime and size, and the counts in `models/` and `screenshots/`, were unchanged.

Not yet tried with the window on screen.

### Environment incident

Running the tests with `uv run` (on `desktop-corrections`, before this branch) re-synced `.venv` to `pyproject.toml`. It upgraded about 46 packages and removed undeclared ones. That broke things in two ways:

- **`setuptools` 84 dropped `pkg_resources`**, which `openai-clip` imports. It's pinned now (`99upstream_clip_sketch.md`).
- **scikit-learn went from 1.8.0 to 1.9.1,** and the pickled models (trained with 1.8.0) failed to load with `No module named '_loss'`. Found by the headless sandbox run, and fixed by reinstalling `scikit-learn==1.8.0`. Logged in `STATUS.md` as an open item.

Other packages, such as torch and numpy, stay at the versions the sync installed; the exact earlier versions weren't recorded. Run things the README's way, `.venv/bin/python -m …`, never `uv run`.

## Phase 2: the sandbox bar (2026-11-21)

- **`SandboxBar` lives in `sandbox.py`,** so `v2app.py` only creates it, at the very top of the window, and calls `show_muted()` from `_update_status()`. That already runs after every frame and every correction, so the indicator follows mutes from the FSM, Wrong mute and Missed ad alike.
- **The bar holds:**
  - "**SANDBOX** · writing to /tmp/hush_sandbox_…";
  - True and Predicted radio groups (ad / content / neither) that write to `SandboxControls`;
  - "🔇 Muted" or "🔊 Sound on" on the right.

  The radio buttons use `NoFocus`, so the grid keeps the label keys.
- **`WA_StyledBackground` is needed** for a plain `QWidget` to paint its stylesheet background.
- **Checked offscreen** by grabbing the window. The bar is legible, and forcing "predicted: ad" mutes Hush and fills the grid with red `ad 95%` frames.
- **Tests (`TestSandboxBar`):**
  - the bar exists only in the sandbox;
  - it shows the sandbox path;
  - the Predicted button sets the next frame's prediction;
  - the True button sets the controls;
  - the mute indicator follows a forced mute and a Wrong mute;
  - no button takes keyboard focus.

  The suite is at 344 tests.
- **Not done:** the log lines "Extension connected" and "Telling extension to capture" still appear in the sandbox. They come from the app's normal path and are harmless, so I left them.

## Verified and merged (2026-11-21)

Tried in the real app: the bar, forced mutes and the corrections all work. One surprise: selecting a frame doesn't freeze the grid. That's expected, because freezing is feature 08 Phase 1 and lives on `desktop-corrections`, which `main` doesn't have yet. Merged `sandbox` into `main`.

## Emoji frames (2026-11-21, on `desktop-corrections`)

Reading "true: content / predicted: ad" on every thumbnail was tiring, and the prediction was redundant: the border color already shows it. Each frame now shows its number on the left and a picture of the true label on the right: ⚾ content, 🤑 ad, a drawn gray square for neither (Unicode has no gray square emoji). The bar's True buttons carry the same pictures as icons.

- Pillow draws color emoji from a bitmap font at its one native size (Apple Color Emoji: 160 px, Noto Color Emoji: 109), so `truth_tile` draws at that size and scales. `EMOJI_FONTS` lists the macOS, Windows and Linux fonts; without one, the tile writes the label instead and logs a warning.
- `render_frame(number, truth)` dropped the prediction argument.
- Done on `desktop-corrections` while verifying 08, so it reaches `main` with 08.
