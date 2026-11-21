# Phone Remote — Notes

## Phase 1: classifier hot-swap (2026-11-14)

- **Swapping keeps state.** `FramePipeline.swap_classifier(bundle)` replaces only the classifier. `HushApp._install_model` uses it whenever the new bundle's extractor matches the running pipeline (`can_swap`), so the FSM (mute state, override, streaks), frame history and temp frames all carry over and CLIP isn't reloaded. A bundle with a different extractor still gets a fresh pipeline.
- **`FramePipeline` now takes a bundle, not a path.** `_load_model` was going to validate the bundle in order to choose between swapping and rebuilding, and the old constructor would have loaded the same `.joblib` a second time. `bundle_extractor()` holds the `"resnet50"` default for legacy bundles that used to be inlined.
- **Teardown unmutes and is reused.** `_teardown_live` now unmutes if the FSM it's discarding was muted. That fixes a related way to end up stuck muted: switching to Training Data mode while muted left the tab muted with nothing tracking it. `_switch_to_live` and `closeEvent` now call `_teardown_live` instead of repeating parts of it. `_switch_to_live` previously cleaned up the pipeline but never deleted the history's temp files.
- **Tests.**
  - `tests/test_frame_pipeline.py`: swap behavior (new classifier used, mute and override state kept, temp frames kept, mismatched extractor rejected).
  - `tests/test_model_install.py`: the swap-or-rebuild decision and teardown. It calls the `HushApp` methods on a `SimpleNamespace` stand-in, so no `QApplication` is needed.
  - The suite went from 161 to 174 tests.
- **Unexplained warning.** One full test run showed an intermittent `ResourceWarning` ("Enable tracemalloc…"). It didn't come back in the next three runs, two with this change and one without, so I didn't chase it further.
- **Verified in the real app (2026-11-21).** I swapped to another CLIP model while Hush was muted during a live stream. There was no freeze, the tab stayed muted, and Hush unmuted on its own when content returned. Merged to `main`.

## Phase 2: correction logic (2026-11-21)

- **`corrections.py`** holds two pure functions:
  - `last_mute_episode(history)` finds the frames behind Hush's newest mute.
  - `guess_ad_start(features)` finds where a missed ad probably started, using a single change point over the CLIP features.
- **Per-frame records.** `FrameResult` now records `muted` (the FSM state after the frame) and `features` (the extractor's vector, which used to be thrown away). Together they make episodes and ad starts recoverable from history alone.
- **Deviations from the plan:**
  - **`CorrectionRecord` lives in `frame_pipeline.py`**, not `corrections.py`. It's created and reversed by `FramePipeline.relabel_frames()` and `undo_correction()`, and `corrections.py` already imports `FrameResult` from there, so putting it in `corrections.py` would have made the import circular. It has no `kind` field yet. Phase 3 can add one if the page needs it.
  - **The shared live relabel helper is `FramePipeline.relabel_frames()`**, not a `_relabel_live` method on `HushApp`. The pipeline already owns live-frame storage, and keeping it there makes it testable without Qt. The desktop's selection relabel and the zoom window's live relabel both call it now.
  - **`relabel_frames` records only the previous label per frame.** A previous label of `None` means "unlabeled temp file", which already implies the frame wasn't relabeled. So the planned `(was_relabeled, old_label)` pair was redundant.
  - **The lookback constants (`MISSED_AD_MAX_LOOKBACK_S`, `MISSED_AD_FALLBACK_S`) are deferred to Phase 4,** where the missed-ad flow uses them.
- **Floating-point rounding.** Identical frames don't produce exactly zero spread after normalization, so `guess_ad_start` treats spread ≤ `NEGLIGIBLE_SPREAD` (1e-9) as nothing to split. A test caught this.
- **Undo is real.** `unrelabel_frame` deletes the DB row (and any cached features) and moves the JPEG back into the temp dir, so an undone frame ages out like any unlabeled frame.
- **The intermittent `ResourceWarning` is explained.** `LabelStore` has no `close()`, and `train.py` (twice), `model_browser.py`, `train_dialog.py` and `settings_dialog.py` open their own connections that only get closed when garbage-collected. GC timing decides whether pytest catches one. This predates this feature, so it's recorded in STATUS rather than fixed here.
- **Tests.** `tests/test_corrections.py` is new (16 tests), and `test_frame_pipeline.py` gained tests for the per-frame records and relabel/undo. The suite went from 174 to 199 tests.

## Phase 3: remote server, page, and Wrong mute (2026-11-21)

- **`remote_server.py`** is a separate FastAPI/uvicorn server on its own daemon thread, listening on `0.0.0.0:<port>`. `HushServer` is untouched and still listens on localhost only.
  - The GUI thread publishes an immutable `RemoteSnapshot` from `_update_status()`, which already runs after every frame and state change, and after each remote command.
  - Each POST is validated, then emitted through `SignalBridge.remote_command` and handled on the GUI thread.
- **Bind failures.** When uvicorn can't bind, it calls `sys.exit(1)`. In a daemon thread that raises `SystemExit`, so `_run` catches it, logs "Phone remote could not start on port N", and the app carries on. I checked this by starting two servers on the same port.
- **Request validation.**
  - A bad label gets FastAPI's **422** from the `Literal` type, rather than the 400 the plan said. Unknown frame ids get 400.
  - Thumbnails are served only for ids in the current snapshot, and get a 404 if the file has since been evicted or moved.
  - `openapi_url=None` turns off the schema endpoint on the LAN-facing server.
- **Wrong mute.**
  - Unmuting reuses the extension's manual-unmute path (`server.unmute()` plus `_pending_user_unmuted`), so the FSM's existing override prevents an immediate re-mute.
  - An episode is identified by its mute frame's `frame_id` (the file name, which stays the same when relabel moves the file). That's how a second press becomes a no-op.
  - Undo clears the "already corrected" marker, so the same episode can be fixed again.
- **Remote commands are ignored outside Live mode,** and when no model is loaded. In those cases the phone shows NOT MONITORING or NO MODEL.
- **History.** History is now 150 frames (5 min). The desktop grid shows the newest 40 (`LIVE_DISPLAY_SIZE`) through `_live_display_items()`. A frame that scrolls off the desktop grid is deselected, so it can't stay selected where you can't see it.
- **`FrameResult.frame_id` and `display_label`** are new properties. `display_label` replaces logic that was duplicated in `FrameThumb`.
- **The setting.** `KEY_REMOTE_PORT` is in the Settings dialog, where 0 shows as "Off", and is read once at launch. `--remote-port` overrides it. The URL appears in the desktop status bar.
- **The page.**
  - The page is `remote_page.html`, loaded with `importlib.resources`.
  - Grid cells are reused across polls by `frame_id`, so the browser doesn't re-request thumbnails every 2 s. Polling stops while the page is hidden.
  - Labels map to `lbl-mute` / `lbl-content` / …, never `ad`. A test greps class names, ids and `classList` calls for ad-blocker bait.
- **Shared test doubles.** The fake pipeline moved from `test_frame_pipeline.py` to `tests/fakes.py`, so the new command-handler tests can share it.
- **Checked by hand.**
  - I served the real page with synthetic frames at a 375×812 viewport. The layout was right, tapping a frame opened the label bar, and the Ad and Undo taps reached the server as `relabel` and `undo` commands.
  - That wasn't the full app, the real extension, or a real phone.
- **Tests.** `tests/test_remote_server.py` and `tests/test_remote_commands.py` are new. The suite went from 199 to 233 tests.

## Phase 3 follow-ups: live on/off and the frame viewer (2026-11-21)

- **The remote is now a checkbox, with a default port.** Settings → Phone remote is a checkbox, then "port" and the port field, which is greyed out while the box is unchecked. It's still off by default, because a fresh install of a public project shouldn't open an unauthenticated control page on the user's LAN without them choosing to.
  - **It applies immediately.** `HushApp._sync_remote()` compares the wanted port (`remote_port_to_use(cli_port, enabled, port)`) with the running server's port, then stops, starts or moves the server as needed. It runs at launch and after every Settings change.
  - **The signal is connected once.** `remote_command` is now connected in `__init__`, not on every start, so restarting the server can't connect the same handler twice.
  - **Restarting on the same port.** `RemoteServer.stop()` joins the thread for up to 2 s (`SHUTDOWN_TIMEOUT_S`). I checked by hand that stopping and immediately restarting on the same port binds fine.
  - **The uvicorn server is now built in `start()`,** so `stop()` works even before the thread has run.
- **The status bar reports a failed bind.** `RemoteServer.failed` is set when uvicorn can't bind the port, and the status bar then says "port N unavailable" instead of showing a URL that doesn't work.
- **Tap-to-view.** Tapping a frame (in the grid or in the last-action strip) opens a full-screen viewer with the large image and big label buttons. The image is fixed to that `frame_id`, so it doesn't move as new frames arrive. Only the caption updates from polls.
  - If the frame ages out while it's open, the viewer says so and disables the buttons.
  - Choosing a label closes the viewer only if Hush accepts it. Otherwise the viewer shows a note.
  - This replaces the old bottom label bar.
- **Checked by hand** in a 375×812 browser with synthetic frames:
  - the viewer opens full screen;
  - a label tap sends `relabel` and closes the viewer;
  - the aged-out message appears and disables the buttons.
- **A suspected bug, found while wiring Settings.** Picking a model through Settings → Browse doesn't load it until restart, because the dialog saves the settings before `_apply_settings` compares against them. It's recorded in STATUS and not fixed here.
- **Tests.**
  - `tests/test_remote_settings.py` is new, covering sync on/off, port change, CLI precedence, status text and `setting_is_true`.
  - `tests/test_settings_dialog.py` is new. It's the first dialog test, and it uses Qt's offscreen platform to check that the checkbox enables and disables the port field.
  - The suite went from 233 to 255 tests.
