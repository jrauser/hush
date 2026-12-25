# Core v1 scripts — Notes

What we learned. The v1 scripts were deleted in `459e4e6`; the full build diary is this file at `5ded144`.

## Glad we did

- **Image features rather than color histograms.** Histograms would fail on exactly what you want to hear: athlete bios, studio commentary and halftime panels have no green field. Pretrained features carry the look of broadcast versus advertising.
- **Gradient boosting over a random forest.** On the same 1,007 frames, about 7 content to 1 ad, ad recall went from 45% to 87% and AUC from 0.985 to 0.993. Look at ad recall as well as AUC: the forest's AUC hid how many ads it missed.
- **`neither` is a real, trained class.** John watches while cooking and tabs away to recipes. Teaching the model that screen is cheap, and holding the mute state while it shows avoids guessing with no information. `ignore` is for corrupted frames and is never trained on.
- **Only corrected frames are kept.** The rest live in a temp dir until they age out, so disk use doesn't grow with the length of a session.
- **Delete is permanent, with no undo.** It's there for accidentally capturing something private.

## Remember

- **Mobile ad blockers hide elements whose CSS class contains "ad".** The first phone page (a Flask server in `monitor.py`; `git show 6ebd2c0:monitor.py`) lost its Ad button and its ad frames until the classes were renamed. A test guards the current page.
- **Combine training data across sports** rather than keeping a model for each. Ads look alike everywhere, and content differs but is plainly not an ad. If AUC drops after adding a sport, `--model` allows separate models. `class_weight='balanced'` doesn't balance sports within `content`, so watch the confusion matrix. This was reasoning from UFC-only data, not a measurement.
- **A fold can lack a class,** so map `predict_proba` columns through `clf.classes_` rather than assuming their order.
- **The mute threshold matters little.** Anything from 0.2 to 0.8 gave a false positive rate under 3% (v1 model).
- **Homebrew Python doesn't use the macOS certificate store,** so torch's weight downloads can fail with an SSL error. Fetching the file with `curl` into `~/.cache/torch/hub/checkpoints/` gets around it.
- **`training_runs.n_not_ad` holds content + neither.** The name predates the three-class labels.

## Considered and not pursued

- **Audio detection.** Crowd noise is a strong signal, but some ads use stadium sound, bios have ad-like music, and capturing audio on macOS needs a virtual driver. Possibly a second opinion one day.
- **DINOv2 features.** More modern than ResNet-50, but ResNet was simpler to start with. CLIP later replaced it (`04training_ui_notes.md`).
