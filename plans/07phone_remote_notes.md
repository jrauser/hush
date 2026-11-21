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
