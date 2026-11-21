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
