# Training UI (v2.1) — Notes

What we learned. The full build diary is this file at `5ded144`. Feature 10 later replaced the two modes with switches and a Review window.

## CLIP beats ResNet-50

On the same labeled frames with the same classifier (2026-03-31):

| Extractor | CV AUC |
|---|---|
| ResNet-50 | 0.962 |
| CLIP ViT-B/32 | 0.988 |

Probably because CLIP was trained on image and text pairs that include advertising, so its features already separate an ad from a broadcast. CLIP is the default.

## Glad we did

- **Selection is pure logic with no GUI** (`SelectionManager`), so one set of rules serves every grid and is tested directly.
- **`train_model()` returns a result and reports progress through a callback.** The command line, the Train dialog and Retrain all use it.
- **A warning when training mixes sources.** Full-screen captures and tab captures can look different, so check the metrics after mixing them.
- **With no model, the app says so and starts you collecting frames.** At first it said LIVE and silently dropped every frame.
- **Two progress bars for training,** extraction and cross-validation. With one bar reused for both, you couldn't tell how far along it was.

## Wish we'd done differently

- **Given files unique names from the start.** Two frames in the same second got the same name and crashed the app: the `id()` meant to tell them apart gets reused by Python. Names now go down to the microsecond. Every training run also overwrote `classifier.joblib`, leaving rows in the database for models that no longer existed; each run now has its own file, and `model_path` is unique.
- **Kept one copy of a frame's state.** Labeling during capture wrote to the database but not to the list on screen, so the tile didn't change and it looked as if the label hadn't taken.

## Remember

- **`roc_auc_score` with exactly two classes wants one column of scores,** not two. This happens whenever `neither` has no frames yet, which is common early on.
- **Python reuses `id()` values.** Never use one as an identity that outlives the object.
- **Fixed pixel sizes break when the app's font changes.** Controls sized for a smaller font were clipped at 14 pt.
