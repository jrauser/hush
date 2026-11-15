# Fish for Labeling Errors (v2.2) — Notes

## v2.2 — Fish for labeling errors (2026-04-02)

### "Training Data" mode rename

"Bulk Capture" mode renamed to "Training Data" throughout the UI and README. The Start Capture button is now labeled "Bulk Capture" and is disabled (dimmed) when the extension is not connected. Internal constant `MODE_BULK` and code comments unchanged.

### Score sort

A "Sort" combo ("Newest first" / "Suspicious first") was added to the Training Data controls bar. Selecting "Suspicious first" scores all labeled frames using the active model and sorts ascending by `P(true_label)` — the frames the model most disagrees with come first. `P(ad)` is shown on each thumbnail caption (same as live mode), so the direction of the disagreement is immediately visible.

Scoring uses **out-of-fold predictions** saved in the model bundle during cross-validation, not `predict_proba` on the full training set. Using `predict_proba` on training data was tried first and produced 100% / 0% for every frame (the classifier perfectly memorizes its training data). OOF predictions are unbiased because each fold's predictions come from a model that never saw those samples during training. The OOF probs are already computed during the CV loop — saving them adds zero extra compute.

The score cache (`_score_cache`) is cleared whenever the active model changes. If the active model changes while the Training Data view is open, the grid refreshes automatically.

Old model bundles (no `oof_probs` key) fall back to `predict_proba` on cached features with a log warning.

### Zoom window improvements

- **Arrow navigation tracks selection**: `ZoomWindow` emits a `navigated(path)` signal on every frame change. `HushApp` uses the path to update the background grid selection, so the blue highlight always matches what's shown in zoom.
- **Label keys no longer close zoom**: pressing A/C/N/X applies the label, removes the frame from the zoom's local list (consistent with filtering — a relabeled frame disappears from a class-filtered view), and advances to the next frame. At the last frame it stays put. Escape still closes.
- **Undo works in zoom**: Ctrl+Z / Cmd+Z in the zoom window emits `undo_requested` back to the main window. Zoom relabels now push to `_undo_stack` (they previously did not, so undo was silently a no-op).

### "WAITING FOR EXTENSION" status

The "DISCONNECTED" status display text was changed to "WAITING FOR EXTENSION" in both Live and Training Data modes. More actionable than "DISCONNECTED".

### Selection eviction in live monitor

Frames scroll off the live history grid when the deque is full and a new frame arrives. Previously, a selected frame that scrolled off would remain in the `SelectionManager` set — pressing a label key would then silently relabel it even though it was no longer visible. Fixed by calling `sel.deselect(old.path)` at the eviction point before `delete_temp_file`. Added `SelectionManager.deselect(key)` for this purpose.
