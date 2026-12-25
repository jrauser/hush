# Sandbox — Notes

What we learned. The full build diary is this file at `5ded144`.

## Glad we did

- **Built the sandbox in the middle of feature 08.** Corrections had been waiting on real mistakes in real games. With forced predictions, any case takes seconds to set up, and most of 08's and 10's design changes came from trying things there.
- **Said loudly where it's writing** (John's idea). The path is in the bar, the window title and the log, and Hush refuses to start if any path is outside the sandbox.
- **Proved the isolation test by breaking the code.** Dropping the model path from Retrain, pointing the database at the real one, and removing the screenshot-folder guard each make a test fail. The test runs from inside a fake production folder, so a write to a default relative path is caught.
- **Made `models_dir` required, with no default.** A caller that forgets it fails, instead of quietly writing to the real `models/`.
- **The synthetic source looks just like the extension's server,** so the app runs its ordinary code.
- **Pictures of the true label (⚾ 🤑) instead of words.** "true: content / predicted: ad" on every tile was tiring to read, and the border already shows the prediction.

## Remember

- **Never use `uv run` here;** use `.venv/bin/python -m …`. It re-syncs `.venv` to `pyproject.toml`. Once, that upgraded about 46 packages and broke two things: CLIP lost `pkg_resources` (now pinned; `99upstream_clip_sketch.md`), and scikit-learn went from 1.8.0 to 1.9.1, which can't load models trained with 1.8.0 (an open item in STATUS).
- **Settings start empty in the sandbox,** so the phone remote needs `--remote-port` or a visit to Settings.
- **The sandbox can't judge the classifier.** Its predictions are forced and its frames are drawings, so anything about how well Hush predicts needs a real stream.
- **Pillow draws color emoji only at the font's one native size** (Apple's 160 px, Noto's 109), so draw at that size and scale.
- **A plain `QWidget` needs `WA_StyledBackground`** to paint a stylesheet background.
