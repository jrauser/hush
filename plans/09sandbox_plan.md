# Sandbox — Plan

**Status:** COMPLETE. Verified in the real app and merged to `main`.

---

## Overview

`python -m hush.v2app --sandbox` runs the app with two changes (see `09sandbox_sketch.md`):

- **Frames are synthetic.** Hush draws them itself, on a timer, as text on a plain background: `#42 / true: content / predicted: ad`. A sandbox bar sets what the next frames say. The prediction in the bar overrides the classifier's.
- **Storage is throwaway.** The database, screenshots and trained models go to a fresh directory under `/tmp`, shown in the window at all times. Hush never deletes it; macOS clears `/tmp` on its own. The real active model is loaded read-only.

Because the sandbox exists so that mistakes can't touch real data, it has several separate guards against exactly that (see **Guarding the real data**).

Everything else runs unchanged: feature extraction, the mute FSM, the grid, corrections, undo, retrain, the phone remote, and Training Data mode. The sandbox swaps out the two ends of the system, the frame source and the storage locations, and nothing in between.

The work is on the `sandbox` branch, cut from `main`, in two phases. Feature 08 is paused on `desktop-corrections`. Once this merges, 08 is brought up to date with `main` and verified with the sandbox.

---

## Design

### The seam: a synthetic frame source in place of the extension server

`HushApp` talks to the extension only through `HushServer`, and only through a small surface:

- `start()`, `stop()`;
- `set_mode(mode, interval_sec)`: "active" starts captures every `interval_sec`, "idle" stops them;
- `mute()`, `unmute()`;
- `extension.connected`, `extension.muted`;
- the `on_frame(FrameData)` callback.

A new `SyntheticSource` in `src/hush/sandbox.py` provides the same surface:

- `set_mode("active", interval_sec)` starts a `QTimer` at that interval, and "idle" stops it. Pause, Bulk Capture and the Settings interval all work as they do with the extension.
- Each tick draws a frame from the current controls and calls `on_frame`.
- `mute()` and `unmute()` set `extension.muted` and log the change. Nothing is audible.
- `extension.connected` is always true.

`HushApp.__init__` builds a `SyntheticSource` instead of a `HushServer` when `args.sandbox` is set. In the sandbox, no extension server is started at all. That avoids a port clash with a real Hush on 9099, and stops the real extension from connecting and sending real frames into the sandbox.

The timer runs on the GUI thread, so `on_frame` runs there too, and the frame's labels and the prediction override are read in the same tick. There's no race between what a frame says and what it's classified as.

### The frames

`render_frame(number, truth, predicted) -> bytes` draws a JPEG with Pillow. It uses the same size as a typical extension capture, with three lines of large text on a plain background. Pillow's `ImageFont.load_default(size=…)` gives scalable text without shipping a font; it needs Pillow 10.1, so the minimum version moves from `>=10.0` to `>=10.1`.

The frame number is the sandbox's own running count, so it matches the `#` you see in the grid and in log lines.

### The prediction override

`FramePipeline` gains an optional `prediction_override: Callable[[], Optional[str]]`:

- When it returns a label, `process_frame` still runs the extractor and the classifier, so features and timing are real. It then replaces the classifier's probabilities with a confident one-hot vector (`OVERRIDE_CONFIDENCE = 0.95`, the rest shared between the other two classes) for that label. The frame is never "uncertain", and the FSM sees exactly the label you chose.
- When it returns `None`, or isn't set, nothing changes.

The override is an attribute of the pipeline, not a wrapped classifier, so it survives `swap_classifier` after a sandbox retrain. `_install_model` passes it in when it builds a new pipeline. Outside the sandbox it's always `None`.

### Storage

`--sandbox` creates a directory with `tempfile.mkdtemp(prefix="hush_sandbox_", dir="/tmp")` and points the app's paths into it. The directory is under `/tmp` on purpose. Python's default temp directory on macOS is a long `/var/folders/…/T/` path that's hard to recognize. `/tmp/hush_sandbox_ab12cd` always looks the same, so a glance tells you it's right.

| | Normal | Sandbox |
|---|---|---|
| Database (labels, settings, training runs) | `--db`, `hush.db` | `<tmp>/hush.db`, new and empty |
| Screenshots | `--screenshot-dir`, `screenshots/` | `<tmp>/screenshots/` |
| Trained models | `models/` | `<tmp>/models/` |
| Starting model | active model in `hush.db`, else `--model` | the same, read without writing |

- **Settings are isolated for free,** because they live in the database. The sandbox starts with default settings, the phone remote off, and the default 2 s interval. Changing Settings in the sandbox never touches the real ones.
- **The models directory is hardcoded today** as `'models'` in `train.default_model_path()` and `train_dialog.py`. Both take a `models_dir` instead: `HushApp` passes `args.models_dir`, which defaults to `models` and is set to `<tmp>/models` in the sandbox. Retrain passes the same `model_out` to `TrainWorker`. Running `python -m hush.train` by hand keeps its current default.
- **Reading the real active model without writing.** Opening `hush.db` through `LabelStore` would create tables and run migrations. A new `label_store.read_setting(db_path, key)` opens the database read-only (`sqlite3.connect("file:…?mode=ro", uri=True)`) and returns `None` if the file or table is missing.
- **Nothing is deleted on exit.** The directory stays in `/tmp` until macOS clears it (files unused for about 3 days, and at reboot). A session is a few hundred small JPEGs, so leftovers cost almost nothing, and you can look inside after a session.

### Guarding the real data

The worst possible bug in this feature is one that writes to or deletes your real data while you think you're in the sandbox. There are four separate guards, so any one failing isn't enough:

1. **No bulk delete.** The sandbox never deletes its directory, so it has no `rmtree` that could be pointed at the wrong place. Removing that code is safer than guarding it.
2. **Hush refuses to start if any write path is outside the sandbox.** After the paths are rewritten, `check_sandbox_paths(root, paths)` checks two things:
   - the root resolves (`realpath`) to a directory directly under `/tmp`'s real path, and its name starts with `hush_sandbox_`;
   - the database, screenshots and models paths all resolve inside that root.

   If either check fails, `main()` logs the offending path and exits before any window opens. This catches a future change that quietly forgets to redirect one path.
3. **The real database is only ever opened read-only.** `read_setting` uses SQLite's `mode=ro`. The only real file the sandbox touches is the starting model, and only `joblib.load` reads that.
4. **You can see where it's writing.** The window title, the sandbox bar and a loud startup log line all show the sandbox directory (see **Making it obvious**). Anything other than `/tmp/hush_sandbox_…` means trouble. In practice, guard 2 would already have stopped the app.

A test checks the whole set (see Phase 1's tests). It runs a sandbox session against a fake production directory and proves that nothing in it changed.

### Making it obvious

- The window title is "Hush — SANDBOX — /tmp/hush_sandbox_ab12cd".
- At startup, one prominent log line: `SANDBOX: all data goes to /tmp/hush_sandbox_ab12cd`, followed by the database, screenshots and models paths.
- The sandbox bar sits at the very top in a warning colour, above the header, in both modes. It reads, for example: **SANDBOX · writing to /tmp/hush_sandbox_ab12cd** · True: ◉ad ○content ○neither · Predicted: ○ad ◉content ○neither · 🔇 Muted.
- The controls are groups of radio buttons, which take one click and show the current state at a glance. They use `NoFocus`, so they never take keys away from the grid.
- The mute indicator follows `SyntheticSource.extension.muted`: "🔇 Muted" or "🔊 Sound on".

### Frame rate

The sketch asks for a frame-rate control. Settings already has the live monitoring interval, down to 0.5 s, and in the sandbox that setting is isolated. So I'm not adding a second control: set 0.5 s once in sandbox Settings. A new mute then takes about 1 s instead of 4 s. The same goes for the Bulk Capture interval.

### Starting it

```bash
.venv/bin/python -m hush.v2app --sandbox
```

`--sandbox` can be combined with other flags. For example, `--remote-port 5151` runs the phone remote on a port that doesn't clash with a real Hush. With `--sandbox`, `--db` names the real database to read the starting model from (it's never opened for writing), `--model` is still the fallback, and `--screenshot-dir` isn't used.

---

## Phase 1 — Throwaway storage and synthetic frames

- `src/hush/sandbox.py`:
  - `SANDBOX_DIR_PREFIX` and `SANDBOX_PARENT` (`/tmp`);
  - `make_sandbox_dir()`;
  - `check_sandbox_paths(root, paths)`, which raises `SandboxPathError` naming the offending path;
  - `render_frame(number, truth, predicted)`;
  - `SyntheticSource(on_frame, controls)`;
  - `SandboxControls`, a small plain dataclass with `truth` and `predicted`, both defaulting to "content".
- `label_store.read_setting(db_path, key)`.
- `train.default_model_path(models_dir)` and `train_dialog` take the directory. `args.models_dir` is added.
- `v2app.main()`:
  - `--sandbox` rewrites `args.db`, `args.screenshot_dir` and `args.models_dir`;
  - it resolves the starting model from the real database first;
  - it runs `check_sandbox_paths` and exits if the check fails;
  - it logs the startup line;
  - `HushApp` builds a `SyntheticSource` when `args.sandbox` is set;
  - the window title shows the sandbox directory.
- The pipeline's `prediction_override`, wired to `SandboxControls.predicted`.

At the end of Phase 1 the sandbox works with fixed defaults: content frames, predicted content. A test can change the controls, but there's no UI for them yet.

### Tests

- **`test_sandbox.py`** (no Qt, unless a test says otherwise):
  - `render_frame` returns a JPEG that Pillow can open, with the expected size;
  - different labels give different images;
  - `SyntheticSource`:
    - "active" starts frames at the interval and "idle" stops them (offscreen Qt with a short interval, or by calling the tick directly);
    - each frame reflects the controls at that moment;
    - mute and unmute set `extension.muted`;
    - it's always connected.
  - `make_sandbox_dir` creates the directory under `/tmp` with the prefix.
  - `check_sandbox_paths` accepts a correct set of paths and rejects each of these:
    - a root outside `/tmp`;
    - a root without the prefix;
    - a write path outside the root;
    - a path that escapes through `..`;
    - a path that escapes through a symlink.
- **`test_label_store.py`:** `read_setting` returns the value; returns `None` for a missing file or table; and leaves the database file unchanged (same bytes and mtime) and creates no new file.
- **`test_frame_pipeline.py`:**
  - the override forces the label and isn't uncertain;
  - `None` leaves the classifier's prediction alone;
  - the override survives `swap_classifier`.
- **`test_train.py`:** `default_model_path(models_dir)` puts the model in that directory.
- **CLI tests:**
  - `--sandbox` puts all three paths under one new temp directory;
  - the starting model comes from the real database's active-model setting;
  - the real database isn't modified.
- **Offscreen `HushApp` test:**
  - in the sandbox, no `HushServer` is created;
  - with the controls set to true content and predicted ad, two frames make Hush mute (`extension.muted` is true), and Wrong mute then finds the episode;
  - closing the window leaves the sandbox directory in place.
- **The real data is untouched** (`test_sandbox_isolation.py`).
  - Set up a fake production directory with a `hush.db` (an active-model setting, a few labeled rows), a `screenshots/` directory with JPEGs, and a `models/` directory with a model.
  - Run a sandbox `HushApp` with `--db` pointing at it:
    - feed frames;
    - relabel;
    - undo;
    - switch to Training Data mode and delete a frame;
    - run a retrain, with `TrainWorker` stubbed to write a model file at the path it's given;
    - close.
  - Then assert that every file in the fake production directory has the same bytes and mtime as before, and that no file was added or removed.

---

## Phase 2 — The sandbox bar

- The bar: True and Predicted radio groups, the mute indicator, and the SANDBOX label. It's built only when `args.sandbox` is set; otherwise it doesn't exist.
- Radio buttons write to `SandboxControls`. The mute indicator is refreshed from `_update_status()`, which already runs on every frame and every mute change.
- README: a "Sandbox" section covering what it's for, how to start it, what's isolated, and the `--remote-port` tip. Add `--sandbox` to the CLI options and update the test count.

### Tests

- The bar exists only in the sandbox.
- Clicking a radio button changes the next frame's truth or prediction.
- The indicator follows mute and unmute.
- The radio buttons don't take keyboard focus.

---

## Implementation order

1. Phase 1. Commit, then run `--sandbox` and check the frames, a forced mute, and that the title and log show `/tmp/hush_sandbox_…`.
2. Phase 2. Commit, then verify in the real app: wrong mute, missed ad and retrain, all driven from the bar. Merge to `main` only after that (per `CLAUDE.md`).
3. Bring `desktop-corrections` up to date with `main`, then verify 08 with the sandbox. (Done by rebasing: the branch was never pushed, so rewriting its two commits was safe and keeps history linear.)

After each phase: ruff, the full test suite (`.venv/bin/python -m pytest`, not `uv run`), `09sandbox_notes.md`, `README.md` and `STATUS.md`.

---

## Non-goals

- **The extension's frame path in the sandbox.** It doesn't change, and it gets used every day.
- **A "use the real model's prediction" option.** The override is always on in the sandbox.
- **Copying the real database into the sandbox.** Retrain needs enough sandbox labels first, which is fine. A copy would point at your real screenshot files, and deleting frames in Training Data mode would delete them.
- **Replaying recorded frames.**
- **Simulating the extension's own mute override** (you muting the tab by hand). There's no tab to mute.
- **Deleting the sandbox directory.** See guard 1.

## Decisions (resolved at review)

1. **No background tint per true label.** Every frame has the same plain background, so the missed-ad guess has to work from the text alone.
2. **No keyboard shortcuts for the sandbox controls.** They're one click each, and A/C/N/X, W and M are already taken.
3. **The four guards in Guarding the real data**, including showing the write location loudly (raised at review), and the sandbox directory under `/tmp` so that location is recognizable.
