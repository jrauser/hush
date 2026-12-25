# Phone Remote — Notes

What we learned. The full build diary is this file at `5ded144`.

## Glad we did

- **A separate server for the phone,** off by default. The extension's server still listens only on this machine. The remote has no password, so a fresh install of a public project shouldn't open one on someone's network without them choosing it.
- **Swapped the classifier in place.** Retraining keeps the mute state, history and feature extractor, so it can happen mid-game. Checked on a live stream (2026-11-21): swapped while muted, no freeze, and Hush unmuted by itself when content came back.
- **Each frame keeps its mute state and features.** They used to be thrown away. With them, the frames behind a mute and the likely start of a missed ad can both be worked out from the history alone.
- **A frame's identity is its file name,** which survives being moved when it's labeled. A second press of Wrong mute can be recognized, and the phone's view stays on the frame you tapped.
- **Undo really undoes.** It deletes the row and moves the image back to the temp dir, so an undone frame ages out like any other.
- **Showed both frames at each edge of a missed ad** (John's review). With one frame per edge, checking a boundary meant stepping back and forth.
- **Logged how far the start guess had to move,** so it can be tuned from real games instead of by feel.

## Wish we'd done differently

- **Unmuted on every way out of monitoring from the start.** Leaving monitoring while muted left the tab silent with nothing in charge of it, and so did leaving just after Missed ad, before the state machine had seen the mute. Anything that discards the monitor has to unmute first.
- **Made the buttons smaller from the start.** Wrong mute and Missed ad took a quarter of the screen each and crowded out the frames. They're now at least 12%.

## Remember

- **uvicorn calls `sys.exit` when it can't bind its port.** In a thread that's easy to miss, so it's caught, and the status bar says the port is unavailable.
- **Don't name a signal `finished` on a `QThread`.** It hides Qt's own, which fires however the thread ends.
- **Identical frames don't have exactly zero spread** after normalization, so compare with a small tolerance.
- **The start guess looks back 60 s for a change in the picture,** and uses the last 10 s if it finds none.
- **The desktop's Train dialog and Retrain don't know about each other,** so both could run at once.
