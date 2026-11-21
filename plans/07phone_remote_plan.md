# Phone Remote — Plan

**Status:** COMPLETE (all four phases). Awaiting real-app verification before merging to `main`.

---

## Overview

A web page served by the desktop app, opened on a phone over home Wi-Fi, for fixing the monitor's two common mistakes without touching the laptop (see `07phone_remote_sketch.md`):

1. **Wrong mute.** One big button means "your last mute was a mistake." Hush unmutes if it's still muted, and relabels the frames from that mute episode as `content`.
2. **Missed ad.** Bracket the ad while it plays (Hush guesses where it started), nudge the edges, then mark it as `ad`. Retrain from the phone, and the new model is hot-swapped in.

Supporting pieces:
- a status banner, Undo, a fallback grid of recent frames, and Pause;
- a fix for the existing model hot-swap bug, which retraining mid-game depends on;
- longer frame history.

The work ships in four phases. Each phase is usable and tested on its own.

---

## Architecture

```
 Chrome extension ──POST /frame, /ws──▶ HushServer (127.0.0.1:9099)  [server thread]
                                              │ Qt signals (SignalBridge)
                                              ▼
                                        HushApp (GUI thread) ── owns history, pipeline, FSM, store
                                          │ publish(snapshot)        ▲ Qt signals (RemoteBridge)
                                          ▼                          │
 Phone browser ──HTTP over LAN──▶  RemoteServer (0.0.0.0:<port>)  [remote thread]
```

- **`RemoteServer`** is a new, self-contained FastAPI app with its own uvicorn server and daemon thread, the same shape as `HushServer`. It doesn't depend on `HushServer` at all.
  - Earlier I suggested running it on `HushServer`'s event loop. A separate thread is simpler, because neither class needs to know the other exists, and one idle thread costs nothing.
- **Reads:** after every state change, the GUI thread builds an immutable `RemoteSnapshot` and calls `remote.publish(snapshot)`, which is a single attribute assignment. Request handlers only read the latest snapshot, so there are no locks, and the GUI's own state is never touched from the remote thread.
- **Writes:** every POST is validated, then emitted as a Qt signal through a new `RemoteBridge`, and handled on the GUI thread. Handlers return `{"ok": true}` right away. The page sees the result on its next poll. That means every phone action runs the same code path as the equivalent desktop action, so this adds no second implementation of mute, relabel or train.
- **Exposure:** `HushServer` stays on `127.0.0.1`. Only `RemoteServer` listens on the LAN, and only when enabled. It has no authentication, which is acceptable on a home network (per the sketch).

---

## Phase 1 — Hot-swap the classifier without resetting the monitor

This fixes an existing bug and ships on its own.

**Problem.** `HushApp._load_model` builds a new `FramePipeline` on every model change. That:
- reloads CLIP on the GUI thread, freezing the app for a few seconds;
- resets the `MuteFSM`. If the tab is muted at the time, it stays muted until the next full ad cycle;
- leaks the old pipeline's temp dir.

**Fix.**
- `FramePipeline.swap_classifier(bundle: dict)` replaces `_clf`, `_label_map` and `_ad_class`. It raises `ValueError` if `bundle["extractor"]` differs from the loaded extractor.
- `FramePipeline.extractor_name` becomes a public read-only attribute.
- `HushApp._load_model(path)`:
  - If a pipeline exists and the new bundle's extractor matches, call `swap_classifier`. The FSM, history and temp dir carry over.
  - Otherwise (first load, or a different extractor), build a new pipeline as today, but first clean up the old one with `delete_temp_file` for each history entry and `cleanup()`, and clear the history. Mixed-extractor history would be wrong anyway.
  - Both paths log which one was taken.
- `load_model()` (the bundle validation) is reused. It doesn't change.

**Tests** (`test_frame_pipeline.py`, using `_make_fake_pipeline`):
- After a swap, the FSM state (`muted`, `override`, streaks) and the temp dir are unchanged, and the next frame is classified by the new classifier.
- Swapping a bundle with a different extractor raises.
- The full-reload path cleans up the old temp dir.

---

## Phase 2 — Correction logic (no UI)

This phase is pure logic, kept out of the GUI so it can be tested directly. New module: `src/hush/corrections.py`.

### `FrameResult` additions (`frame_pipeline.py`)

- `muted: bool` is the FSM's `muted` value *after* this frame. Recording it per frame makes mute episodes recoverable from history alone.
- `features: np.ndarray` is the frame's CLIP vector (512 floats). `process_frame` already computes it and currently throws it away. It's used for guessing where a missed ad started.

### Finding the last mute episode

```python
def last_mute_episode(history: Sequence[FrameResult]) -> list[FrameResult] | None
```

1. Find the newest frame whose `fsm_action == "mute"`. If there isn't one in history, return `None`.
2. Walk back from it over the contiguous frames with `pred_label == "ad"`. That's the streak that triggered the mute, and it includes the mute frame.
3. Walk forward from the mute frame while `muted` is True. That covers the muted period, up to the unmute or up to now.
4. Return the frames in time order.

Manual mutes don't count. They produce no `fsm_action`, so only Hush's own mutes form episodes.

### Guessing where a missed ad started

```python
def guess_ad_start(features: np.ndarray, *, min_segment: int, max_ratio: float) -> int | None
```

- **Input:** the L2-normalized feature vectors of the frames in the lookback window, oldest first. The newest frame is assumed to be ad.
- **Method:** a single change-point search. For each split `k`, compute the within-segment sum of squared distances to each segment's mean, and pick the `k` that minimizes the total. This compares segments, not neighboring frames, so cuts *within* an ad don't fool it.
- **"Clear" change point:** accept the split only if `best_cost / unsplit_cost <= max_ratio` and both segments have at least `min_segment` frames. Otherwise return `None`.
- **Caller fallback:** when the result is `None`, the caller uses a fixed lookback.

Constants, in `corrections.py`:

| Name | Value | Meaning |
|---|---|---|
| `MISSED_AD_MAX_LOOKBACK_S` | 60 | How far back the guess searches. |
| `MISSED_AD_FALLBACK_S` | 10 | Start used when there's no clear change point. |
| `CHANGE_POINT_MIN_SEGMENT` | 2 | Minimum frames on each side of a split. |
| `CHANGE_POINT_MAX_RATIO` | 0.7 | Initial guess, tuned from the logs described below. |

Seconds are converted to frames using the current capture interval.

### Undoing a live relabel

A live frame's first relabel moves its JPEG from the temp dir into `screenshots/` and inserts a DB row. Undo has to reverse that, not just restore the old label.

- `FramePipeline.unrelabel_frame(result)`:
  - deletes the DB row (`LabelStore.delete_screenshots`);
  - moves the file back into the temp dir, so it ages out normally;
  - clears `relabeled` and `user_label`.
- Undo also handles frames that already had a label before the action. For those it restores the previous label with `set_label` instead.

`corrections.py` also defines the record that makes an action undoable:

```python
@dataclass(frozen=True)
class CorrectionRecord:
    kind: str                                    # "wrong_mute" | "missed_ad" | "relabel"
    label: str
    frames: tuple[FrameResult, ...]
    previous: tuple[tuple[bool, str | None], ...]  # (was_relabeled, old_label) per frame
```

Undo is **single-level**: it undoes only the most recent phone action. That covers the "I was slow and relabeled the wrong frames" case from the sketch without the complexity of an undo stack.

### Shared live relabel helper (`v2app.py`)

The per-frame logic in `_relabel_selected_live` and `_on_zoom_relabel` is the same ("first relabel moves the file, later relabels update the DB"). It gets pulled into one helper, `_relabel_live(results, label) -> CorrectionRecord`. The desktop selection, the zoom window and every phone action all call it.

### Tests (`tests/test_corrections.py`)

- **`last_mute_episode`:**
  - no mute in history;
  - still muted (the episode runs to now);
  - unmuted by the FSM;
  - unmuted manually (override);
  - two episodes (the newest wins);
  - the triggering streak broken by `neither`.
- **`guess_ad_start`:**
  - two clear synthetic clusters, where the guess lands on the boundary;
  - a uniform sequence, which returns `None`;
  - an "ad" segment with internal cuts that is still separated from the "game" segment;
  - windows shorter than `2 × min_segment`.
- **Undo:** `unrelabel_frame` removes the DB row and returns the file to the temp dir. Undoing a frame that was previously labeled restores the old label.

---

## Phase 3 — Remote server, page, and "Wrong mute"

After this phase, the first half of the sketch works end to end.

### Enabling it

- The new setting `KEY_REMOTE_PORT` goes in the Settings dialog, labeled "Phone remote port (0 = off)", with default `0`. It's also a `--remote-port` CLI flag that overrides the setting.
  - It needs to be a setting because `Hush.app` always launches with default CLI options.
  - Changes take effect on the next launch, and the dialog says so.
- When enabled, the app logs `Phone remote: http://<hostname>.local:<port>` and shows that URL in the status bar.
- A port that's already in use is logged as an error. The remote stays off and the app keeps running.

### `src/hush/remote_server.py`

```python
class RemoteServer:
    def __init__(self, port: int, page_html: str, on_command: Callable[[str, dict], None]): ...
    def publish(self, snapshot: RemoteSnapshot) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
```

Endpoints:

| Method & path | Body | Action |
|---|---|---|
| `GET /` | | The page. |
| `GET /api/state` | | The latest snapshot as JSON. |
| `GET /thumb/{frame_id}` | | That frame's JPEG. 404 unless `frame_id` is in the current snapshot, so arbitrary paths can never be requested. |
| `POST /api/wrong-mute` | | Correct the last mute episode. |
| `POST /api/undo` | | Undo the last phone action. |
| `POST /api/pause` | | Toggle pause. |
| `POST /api/relabel` | `{frame_id, label}` | Fallback single-frame relabel. |

- Request bodies are validated with pydantic: `label` must be one of the four labels, and `frame_id` must be in the snapshot. Anything invalid gets a 400 and never reaches the GUI.
- `frame_id` is the frame file's basename, which is already unique to the microsecond.
- Unknown routes get FastAPI's default 404.

### `RemoteSnapshot`

A frozen dataclass, built by `HushApp._publish_remote()` after each frame, action, mode change or training update. It contains:

- `status`: LIVE / MUTED / OVERRIDE / PAUSED / NO MODEL / DISCONNECTED / NOT MONITORING. This reuses the same `state_key` logic as `_update_status_live`, pulled out into one function so the desktop and the phone can't disagree.
- `frames`: newest first. Each has its id, display label, P(ad), uncertain, relabeled, and whether it's part of the last action.
- `last_action`: kind, frame ids, and whether it can be undone.
- `missed_ad` and `training`, which are added in Phase 4.
- `thumb_paths`: `frame_id → path`, used only by the server and not serialized.

### "Wrong mute" handler (GUI thread)

1. `episode = last_mute_episode(self._history)`. If it's `None`, or it's the episode the last correction already handled (compare the mute frame's id), do nothing. That's the "pressing twice does nothing extra" rule.
2. If `fsm.muted`: call `server.unmute()` and set `_pending_user_unmuted = True`. That's exactly the path a manual unmute from the extension takes, so the FSM enters its existing override and won't mute again until a content run.
3. `record = self._relabel_live(episode, "content")`, kept as the undo target.
4. Log the episode's size and time span, then re-render and publish.

### Page (`src/hush/remote_page.html`)

The page is a static file loaded with `importlib.resources`. It's not an inline string, so it can be edited and checked as HTML.

- It's one screen, dark, sized for a phone.
- It polls `/api/state` every 2 s, with no polling while the tab is hidden (`visibilitychange`).
- Top to bottom:
  1. **Status banner**, color-coded.
  2. **"Wrong mute" button**: full width, at least 25% of the viewport height. It's disabled when there's no episode to correct.
  3. **Last action panel**: "Marked 7 frames as content", a strip of those thumbnails, and a large Undo button.
  4. **Recent frames grid**: border color shows the label. Tapping a frame opens a bar with Ad / Content / Neither / Ignore.
  5. **Pause/Resume**, small, at the bottom.
- No CSS class or id contains "ad", because mobile ad blockers hide those elements. This is the lesson from v1 (`01core_notes.md`). A unit test greps the page for `class="…ad…"` and `id="…ad…"` so it can't regress.

### History length

- `HISTORY_SIZE` goes from 40 to 150 (5 min at 2 s). The cost is small: 150 temp JPEGs and 150 × 512 floats.
- The desktop grid keeps showing the newest 40 (new constant `LIVE_DISPLAY_SIZE`). Re-rendering 150 widgets every frame would be noticeable, and the desktop doesn't need them. The phone grid shows all 150.

### Tests

- **`tests/test_remote_server.py`**, using FastAPI's `TestClient` with a fake `on_command` that records calls:
  - each endpoint emits the right command;
  - bad labels and unknown frame ids are rejected;
  - thumbs are served only for frames in the snapshot;
  - `/api/state` matches the published snapshot;
  - the page has no ad-ish class or id names.
- **`HushApp`-level handlers** (wrong mute, undo, relabel) are tested on the non-widget logic, in the style of `test_bulk_capture.py`, with a fake pipeline and an in-memory store:
  - the frames are relabeled;
  - the override is set;
  - a second press is a no-op;
  - undo restores everything.

---

## Phase 4 — Missed ad and retrain

### Missed-ad flow (GUI thread state: `MissedAdRange | None`)

| Phone action | Endpoint | Effect |
|---|---|---|
| **Missed ad** | `POST /api/missed-ad/start` | Mute now (`server.mute()` and `_pending_user_muted`, the same manual-mute path the extension uses). Guess the start with `guess_ad_start` over the last `MISSED_AD_MAX_LOOKBACK_S`, or fall back to `MISSED_AD_FALLBACK_S`. Open a range whose end follows the newest frame. |
| **Ad over** | `POST /api/missed-ad/end` | Fix the end at the newest frame and unmute through the manual-unmute path. The FSM's existing behavior then holds off re-muting until a content run. |
| **◀ / ▶** on either edge | `POST /api/missed-ad/nudge` `{edge, delta}` | Move that edge by one frame, clamped to history and to start ≤ end. |
| **Mark as ad** | `POST /api/missed-ad/mark` | `_relabel_live(range, "ad")`, becomes the undo target, and closes the range. |
| **Cancel** | `POST /api/missed-ad/cancel` | Close the range without labeling. Unmute if this flow muted. |

- **Page layout while a range is open:** the main button area is replaced by the start and end frames shown large, each with big ◀ ▶ buttons, plus "N frames, M s" and the Mark and Cancel buttons.
- **Eviction:** if the start frame ages out of history while the range is open, the start clamps to the oldest frame. With 5 minutes of history this should be rare.
- **Logging the guess:** on Mark, log the guessed start, the final start, and the difference in frames, e.g. `Missed ad marked: 14 frames; start guess=change-point, moved -2 frames`. After a few ad breaks, those log lines show whether `CHANGE_POINT_MAX_RATIO` needs tuning.

### Retrain

- **Retrain** (`POST /api/retrain`) starts training in the background. It reuses `_TrainWorker`, moved from `train_dialog.py` into `train.py` or a small `train_worker.py`, so it can be used without the dialog and the dialog keeps using it unchanged.
- Only one training run at a time: a retrain request while one is running is ignored and logged.
- The snapshot's `training` field shows idle, running (stage and %), done (new AUC vs. the previous model's AUC), or failed (message). The previous AUC comes from `training_runs` for the active model path.
- **On success:**
  - `_load_model(result.model_path)`, which with Phase 1 is a hot-swap;
  - persist `active_model_path`, the same setting the model browser writes;
  - publish.

  The new model always becomes active (decided in the sketch). Roll back from the model browser if it's worse.
- **Time:** retraining extracts CLIP features for the newly labeled frames. Everything else is already cached in SQLite. Then it runs 5-fold CV. I'll measure the time during implementation and record it in the notes.

### Tests

- **Missed-ad state transitions:**
  - start → end → nudge → mark;
  - nudge clamping;
  - cancel unmutes only if this flow muted;
  - start-frame eviction clamps.
- **Retrain:**
  - a second request while running is ignored;
  - success swaps the classifier and persists the setting;
  - failure leaves the current model in place and reports the message.

  These use a stub worker, since real training is already covered by `test_train.py`.
- **Remote server:** the new endpoints and body validation.

---

## Implementation order

1. **Phase 1**, hot-swap fix. Commit. This is useful immediately, even without the phone.
2. **Phase 2**, correction logic and tests.
3. **Phase 3**, server, page and Wrong mute. Commit, then use it during a game before going further.
4. **Phase 4**, missed ad and retrain. Commit.

After each phase: ruff, the full test suite, and updates to `07phone_remote_notes.md`, `README.md` (a "Phone remote" section and the CLI option) and `STATUS.md`.

---

## Non-goals

- **Authentication or HTTPS.** This is for a home network only.
- **Labeling from the phone in Bulk Capture mode.** The page shows "not monitoring".
- **Multi-level undo.**
- **Running the remote without the desktop app.**
- **Mute/unmute buttons that don't label anything.** The extension popup still does that. Wrong mute and Missed ad replace them on the phone, because screen space is limited. Revisit after using it during a few games.

## Risks and open questions

- **The change-point guess may be poor on real streams.** For example, studio segments that look neither like game nor ad would blur the split. The fallback and nudging limit the damage, and the logs will show how often it happens.
- **Training while monitoring** runs a second CLIP model on MPS at the same time as the monitor's. That should be fine on Apple Silicon, but I'll confirm the monitor keeps up during a retrain.
- **Desktop Train dialog during a phone retrain.** The two don't coordinate, so starting both trains twice. That's harmless but wasteful. I'll leave it unless it turns out to matter.
