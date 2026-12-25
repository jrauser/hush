# hush

A trainable, automatic mute controller for streaming video. Hush watches a browser tab, classifies what's on screen, and mutes or unmutes the tab accordingly — no cloud, no subscriptions, no fixed rule set.

You train it on your own content by labeling a few hundred frames. It learns whatever visual distinction matters to you: ad breaks vs. live sports, talk segments vs. gameplay, commercials vs. a movie. The motivating use case is muting ad breaks during live sports streams, but the system is general.  Built and tested on macOS, but it should also work on Windows and Linux.

---

## How it works

Hush has two components that talk to each other over a local WebSocket:

- **Chrome extension** — Captures periodic still frames from a browser tab and sends them to the desktop app. Also receives mute/unmute commands and applies them to the tab's audio.
- **Desktop app** — Receives frames, runs the classifier, and stores what you need for training. Its main window shows frames as they arrive and has two switches:
  - **Auto mute** — Runs the trained classifier on incoming frames in real time and sends mute/unmute commands back to the extension. Frames aren't stored unless you correct the classifier. After making corrections, retrain to improve accuracy.
  - **Bulk capture** — Saves a frame every few seconds to label later. Watch a stream for an hour or two, then label the saved frames in the **Review** window. It's on from the start when there's no model yet.

  **Review** (Window → Review) is where you browse and label saved frames, and **Models** (Window → Models) is where you train classifiers (Gradient Boosting on CLIP features, with cross-validation) and choose the active one.

---

## Getting Started

### Prerequisites

- Python 3.13 - On macOS: `brew install python@3.13`
- [uv](https://docs.astral.sh/uv/getting-started/installation/) for environment management
- Google Chrome

### 1. Clone and run setup

```bash
git clone https://github.com/jrauser/hush.git
cd hush
./setup.sh
```

`setup.sh` creates the virtual environment, installs all dependencies, and
pre-downloads the CLIP model weights. Fair warning: the initial install is large
— PyTorch is ~2GB and the CLIP weights are ~350MB (~2.4GB total). Both are
cached after the first install. On macOS it also builds `Hush.app` (see
[Launching from Finder](#launching-from-finder-macos)).

### 2. Load the Chrome extension

1. Open `chrome://extensions` in Chrome.
2. Enable **Developer mode** (toggle in the top right).
3. Click **Load unpacked** and select the `extension/` folder in this repo.
4. The Hush icon appears in the toolbar (grey = disconnected from the desktop app).

### 3. Collect training data

Launch the app:

```bash
.venv/bin/python -m hush.v2app
```

- Click **Enable on this tab** in the Hush extension popup to connect the
  extension. With no model yet, **Bulk capture** is already on (top right): the
  app saves a frame every 7 seconds and shows it in the window, tagged *saved*.
- Let it run through a representative stretch of content — including both the
  material you want muted and the material you want unmuted. A few hundred
  frames of each is enough to start.
- Turn **Bulk capture** off when you have enough.

### 4. Label your frames

Open **Window → Review** (⌘2). It shows every saved frame and works on its own,
so you can label while the app keeps capturing or monitoring. Set the filter to
**Unlabeled** and page through the frames (← →), pressing:

| Key | Label |
|-----|-------|
| `A` | ad — mute this |
| `C` | content — unmute this |
| `N` | neither — hold current state |
| `X` | ignore — discard (blurry, transitional, etc.) |

You can select multiple frames and label them at once: click one, then
shift-click or drag to select a run; ⌘-click adds or removes single frames.
Double-click a frame (or press `Z`) to see it full size; the arrow keys step
through frames and the label keys work there too. `Ctrl+Z` undoes a label.
`D` deletes the selected frames for good. Aim for at least a few hundred
labeled frames across `ad` and `content` before training.

Once you have a model, **Sort: Suspicious first** puts the frames the model
most disagrees with at the top, to catch labeling mistakes. Each frame's
footer shows `P(your label)=X%`: how likely the model thought your label was,
from cross-validation, so it wasn't grading frames it had learned from. Frames
labeled since the model was trained have no score yet and come last; retrain
to include them.

### 5. Train a model

Open **Window → Models** (⌘3) and click **Train Model**. Training runs
cross-validation and reports accuracy, F1, and AUC. If the metrics look good
(AUC > 0.95 is a reasonable bar), select the model and click **Use This
Model**. If not, label more frames — especially whatever the confusion
matrix shows the model is getting wrong.

The first training run may take a few minutes; subsequent runs are faster
because features are cached.

### 6. Monitor a live stream

Once a model is active, **Auto mute** comes on. Click **Enable on this tab** in
the extension popup on your stream tab. The app will start classifying frames
and muting/unmuting automatically. Turn **Bulk capture** off unless you want to
keep collecting frames (with both on, Hush monitors and saves a frame every
few seconds, tagged *saved* in the grid). Both switches are also in the
**Monitor** menu (⌘⇧M, ⌘⇧B).

- Green border = content (unmuted)
- Red border = ad (muted)
- Orange border = uncertain — the model isn't confident
- The footer reads `P(content)=97%`: the model's probability for the label the
  tile shows. That's its prediction, or your label once you've labeled the
  frame, so `P(content)=3%` on a frame you labeled content means the model
  strongly disagrees.
- Click any thumbnail and press `A/C/N/X` to correct a mistake; corrected
  frames are saved for the next retraining run. Shift-click or drag to select
  a run of frames, in time order; ⌘-click adds or removes one.
  Selected frames get a blue ring and a blue check, and keep their
  prediction color.
- While anything is selected, the grid holds still so frames don't move out
  from under you. Monitoring and muting carry on: a strip of small frames
  above the grid shows the new ones as they arrive, and how many there are.
  Press `Esc` (or **Resume**) to clear the selection: over about a second,
  the waiting frames fade out of the strip and into the grid.
- Labeling releases the selection and the grid catches up. `Ctrl+Z` undoes
  the last correction.
- The bar under the header has the same corrections as the phone remote, and
  its buttons change to show what you can do next:
  - **Missed ad** (`M`) mutes now and starts marking an ad Hush missed (see
    below). It's off while Hush has muted, since then the ad wasn't missed.
  - **Wrong mute** (`W`) unmutes and marks the frames behind the last mute as
    content. It's available while Hush is muted and for 5 seconds after Hush
    unmutes on its own; later, select the frames and press `C` instead. Hush
    then stays in OVERRIDE, unmuted, until it has seen 30 seconds of content in
    a row, so a segment where the prediction flips back and forth, like an
    athlete bio, doesn't mute it again and again.
  - **Retrain**, on the right, trains a new model with your corrections and
    switches to it.

  Whenever the header says OVERRIDE, the bar says why and how long it lasts.
  An override after an unmute (Wrong mute, Ad over, or unmuting in the
  browser) has a **Cancel override** button that goes back to normal at once.
  The status bar shows the last correction, training progress, and the
  active model's AUC.
- **Marking a missed ad:** after `M`, the frames Hush guesses are the ad are
  highlighted, and each new frame joins them while the ad plays. Press **Ad
  over** (`M`) when it ends: Hush unmutes and the grid holds still with the
  whole ad in view. The highlighted frames are a selection like any other:
  shift-click the ad's true first frame to fix the start, or click its last
  frame and shift-click or drag to its first. A missed ad is always one
  unbroken run, so ⌘-click acts like a plain click. Then press **Mark as ad**
  (`A`). `C`/`N`/`X` label the highlighted frames that way instead, and
  **Cancel** (`Esc`) drops the missed ad and unmutes. The range is shared with
  the phone, so you can start it on one and finish on the other.
- With **Auto mute** off (header: AUTO MUTE OFF), Hush still shows and
  classifies frames that arrive (for example while Bulk capture runs) but never
  mutes or unmutes, and Missed ad and Wrong mute are off. Turning it off unmutes
  the tab if Hush had muted it.

### Phone remote

Fix the monitor's mistakes from your phone without going to the laptop.
Turn it on in **Settings → Phone remote** (port 5150 unless you change it). It
starts right away and stays on across launches. The app's status bar shows the
address to open on your phone, such as `http://your-mac.local:5150`. The phone
must be on the same Wi-Fi network.

- **Wrong mute**: when Hush muted something it shouldn't have, tap it while
  it's muted (or within 5 seconds of it unmuting). Hush unmutes and labels the
  frames behind that mute as `content`. It then stays unmuted until it has seen
  30 seconds of content in a row.
- **Missed ad**: when an ad plays and Hush didn't mute, tap it. Hush mutes
  and opens a range starting where it thinks the ad began. Tap **Ad over**
  when it ends, nudge either edge a frame at a time with ◀ ▶, then
  **Mark as ad**. It's off while Hush has muted. If Hush muted late, label
  the early frames by tapping them instead.
- **Retrain** trains a new model with your corrections and switches to it as
  soon as it's done, without interrupting monitoring. The page shows the new
  model's AUC next to the old one. If it's worse, go back to the old model
  with **Window → Models** on the laptop.
- **Undo** reverses the last thing you did from the phone.
- **Auto mute off / on** (top right) works like the switch on the laptop.
- Tap any recent frame to see it full screen and relabel it. It stays put while
  new frames keep arriving behind it.

The remote has no password. Anyone on your network can open it, so only turn
it on at home. It's off until you turn it on.

### Improving accuracy over time

Hush gets better the more you correct it. After a session, use **Retrain** (or
**Train Model** in Window → Models) to incorporate your corrections. A few
sessions of active correction usually gets the model to the point where it
rarely makes mistakes.

---

## Reference

### CLI options

```
  --model FILE         Trained model (default: models/classifier.joblib)
  --db FILE            SQLite database (default: hush.db)
  --port PORT          Server port (default: 9099)
  --interval SECONDS   Capture interval in seconds (default: 2)
  --mute-delay N       Ad frames before muting (default: 2)
  --unmute-delay N     Content frames before unmuting (default: 3)
  --bulk-interval N    Seconds between frames Bulk capture saves (default: 7)
  --history-size N     Frames kept in the main window's history (default: 150)
  --screenshot-dir DIR Where stored frames go (default: screenshots/)
  --remote-port PORT   Run the phone remote on PORT, overriding Settings; 0 = off
  --no-model           Start without a model, as on a first run (Bulk capture on,
                       Auto mute unavailable); handy with --sandbox
  --sandbox            Try the app with synthetic frames; everything it writes goes
                       to a new /tmp/hush_sandbox_* directory (see below)
```

`--sandbox` is for trying the app without a game or your real data. Hush makes
its own frames instead of taking them from the extension. Each shows its number
and a picture of what it really is: ⚾ content, 🤑 ad, or a gray square for
neither. An orange bar across the top sets **True** (what the next frames
really are) and **Predicted** (what the model will say, shown as usual by the
frame's border color). For example, true content with predicted ad makes Hush
mute by mistake within two frames, ready for Wrong mute; true ad with predicted
content is a missed ad. There's no tab to silence, so the bar also shows
🔇 Muted or 🔊 Sound on. Setting the monitoring interval to 0.5 s in Settings
speeds things up.

Your active model is read but nothing is written anywhere except the sandbox
directory, which is shown in the bar and the window title, and logged at
startup. Hush never deletes it; macOS clears `/tmp` on its own. Settings in the
sandbox start at their defaults and don't affect your real ones, so to try the
phone remote alongside a running Hush, add `--remote-port 5151`.

### Launching from Finder (macOS)

`setup.sh` builds `Hush.app` in the repo directory. Double-click it, or drag
it to `/Applications` or the Dock. It is a small native launcher (with a 🤫
icon) that runs this repo's code using this repo's `.venv`. It is not a
standalone app, so the repo must stay where it is. Rebuild it after moving the
repo or upgrading Python:

```bash
macos/build_app.sh
```

It needs the Xcode command line tools (`xcode-select --install`). The app
always uses the default CLI options. Its output goes to
`~/Library/Logs/Hush.log`, which is overwritten on each launch. Look there if
the app quits right after you open it.

If something goes wrong while Hush is running, it shows a **Hush hit an
error** dialog and keeps going. That's a bug: click **Show Details** and copy
the traceback into a report. If the same error keeps happening, the open
dialog counts the repeats instead of opening new ones.

### Extension popup

Click the Hush icon to see: connection status, whether it's capturing, the
capture interval, and mute state. An **Unmute** button appears when the tab is muted by Hush,
letting you override it.

### Label taxonomy

| Label | Meaning | Used in training | Monitor behavior |
|-------|---------|-----------------|-----------------|
| `ad` | Content you want muted | Yes | Mute |
| `content` | Content you want unmuted | Yes | Unmute |
| `neither` | Ambiguous (transitions, interstitials, etc.) | Yes | Hold current state |
| `ignore` | Corrupted / unrepresentative | No | — |

---

## Files

```
hush/
├── setup.sh                  One-time setup script
├── macos/                    Hush.app build: launcher.c, Info.plist, icon, build_app.sh
├── pyproject.toml
├── extension/                Chrome extension
│   ├── manifest.json
│   ├── background.js         Service worker: WebSocket, mute control
│   ├── offscreen.js          Frame capture (getUserMedia)
│   ├── popup.html / popup.js Extension popup UI
│   └── icons/                State-colored icons
├── src/hush/
│   ├── v2app.py              Desktop app (PyQt6)
│   ├── app_icon.py           🤫 app icon rendering
│   ├── server.py             FastAPI server (HTTP + WebSocket)
│   ├── remote_server.py      Phone remote server (LAN, opt-in)
│   ├── remote_page.html      Phone remote page
│   ├── sandbox.py            Sandbox mode: synthetic frames, throwaway storage
│   ├── corrections.py        Finds the frames behind a wrong mute, guesses where a missed ad began
│   ├── live_display.py       Which frames the main grid shows, and holding them still
│   ├── frame_pipeline.py     Frame classification pipeline
│   ├── train.py              Feature extraction + classifier training
│   ├── train_dialog.py       In-app training UI
│   ├── train_worker.py       Background training thread
│   ├── model_browser.py      Model browser UI
│   ├── mute_fsm.py           Mute state machine
│   ├── monitor_session.py    Monitoring and corrections, shared by the desktop and the phone
│   ├── error_report.py       Shows unexpected errors instead of quitting
│   ├── toggle_switch.py      The on/off switches in the header
│   ├── grid_widgets.py       Frame tiles, the zoom view, click and drag handling
│   ├── review_window.py      The Review window: browse and label saved frames
│   ├── monitor_bar.py        What the Monitor bar and header show, from named states
│   ├── label_store.py        SQLite persistence layer
│   ├── selection.py          Multi-select helpers
│   └── settings_dialog.py    Settings UI
├── tests/
├── hush.db                   SQLite database — frames, labels, features, training runs (gitignored)
├── models/                   Trained classifiers (gitignored)
└── screenshots/              Captured and labeled frames (gitignored)
```

---

## Running tests

```bash
.venv/bin/python -m pytest tests/ -v
```

597 tests covering: server endpoints, phone remote, WebSocket protocol, resilience/backoff,
frame pipeline, model loading, training, bulk capture, model browser, mute FSM,
selection, database operations, and sandbox isolation.
