# Windows — Notes

What we learned. How it was built is in the commit messages, and what changed from the plan is under Course corrections in `10windows_plan.md`. The full build diary is this file at `5ded144`.

## Glad we did

- **Took the monitoring logic out of the window first (Phase 3), with no visible change,** before rewriting it in Phase 4. `MonitorSession` has no Qt in it, so its tests drive it directly. The stand-in they replaced borrowed 20 `HushApp` methods and needed patching at almost every change to corrections.
- **One rule in one pure function, tested over every combination of states** (`monitor_bar.py`, `stream_interval`). 3,840 states run in the ordinary suite, and adding two switches meant adding rules, not hunting for cases.
- **Tried each phase in the sandbox before starting the next.** Most course corrections came from John using it or looking at screenshots, not from the tests.
- **Made errors announce themselves** instead of only logging them. John: logs won't get read.

## Wish we'd done differently

- **Test the hand-offs between states, not just the states.** Starting without a model was tested, and so was running with one, but not training the first one, the path every new user takes. It left Auto mute disabled until something else refreshed the switches, and only the Phase 5 read-through found it.
- **Label a number with what it measures from the start.** The footer's percentage was P(ad) on every tile, even content ones, and John couldn't tell what it meant.

## Remember

- **PyQt6 aborts the process when an exception escapes a slot,** unless `sys.excepthook` is replaced (`ErrorReporter`). It doesn't cover other threads: the extension server and training.
- **`blockSignals` on a `QAction` also blocks `changed`,** which any widget following the action needs. To stop handlers re-entering, use a flag (`_syncing_switches`).
- **A widget that keeps a `QGraphicsEffect` doesn't scroll with its scroll area.** Remove the effect when its animation ends. An offscreen screenshot can't show this, because it repaints everything.
- **Qt can't make a dialog modal to one window alone:** window-modal blocks the parent's parents too. That's why Train Model still blocks the whole app; Retrain is the way to train without blocking.
- **macOS shows no title on a message box,** so the headline has to be in its text. Native combo boxes keep a fixed height that a 14 pt font overflows, and styling one loses its arrow (hence `assets/chevron_down.svg`).
- **Measure text before fixing a layout.** The tile footer has 132 px at 12 pt bold: "P(neither)=100%" takes 125, but a status tag beside the text doesn't fit.
- **"Every 7 s" out of frames 2 s apart** drifts to 8 s if you wait for the full 7. A save is due within half a capture interval, which gives 6 s.

## Open

- **Zoom stopping before the last frame in Review** (reported 2026-12-12). It also stopped at the end of the page, which is fixed. Stopping *before* the last frame wasn't reproduced: driving the real zoom view reaches it. Possibly a label key, which drops the frame from the zoom's list.
