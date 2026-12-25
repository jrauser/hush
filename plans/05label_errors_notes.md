# Fish for Labeling Errors (v2.2) — Notes

What we learned. The full build diary is this file at `5ded144`.

## Glad we did

- **Scored frames with out-of-fold predictions.** The first try used the model's own predictions on its training frames and got 100% or 0% for every one, because it had memorized them. Cross-validation already produces predictions from models that never saw the frame, so saving them in the bundle costs nothing. Bundles from before this fall back to the memorized scores, with a warning in the log.
- **Labeling in the zoom view moves to the next frame** instead of closing it, so you can work through a whole list there.

## Remember

- **A frame you can't see must not stay selected.** One that scrolled out of the live grid stayed in the selection, and the next label key would have relabeled it silently. Anything that removes or hides frames has to drop them from the selection.
- **Say what to do, not only what's wrong.** The header went from DISCONNECTED to WAITING FOR EXTENSION.
