# Chrome Extension + PyQt6 App (v2.0) — Notes

What we learned. The full build diary is this file at `5ded144`.

## Glad we did

- **Capture and mute one tab, not the whole system.** `tabCapture` keeps working while you're in another tab or app, and only that tab goes quiet. The cost is Chrome's "sharing" indicator.
- **FastAPI, for HTTP and WebSocket on one port.** Flask would have needed a second server.
- **The server talks to the window only through Qt signals** (`SignalBridge`). It has its own thread and event loop, and nothing touches the GUI from it.
- **Classifying lives apart from the app** (`frame_pipeline.py`), so it's tested with a fake classifier, with no model or GPU.
- **A frame that can't be delivered is dropped, not queued,** and losing the connection unmutes the tab.
- **Frames never move sideways.** Newest-first at top left shifted every tile on every frame, which was disorienting. The top row now fills right to left, and rows only slide down. Animating that needs tiles placed by hand: Qt's layouts fight position animation.

## Remember

- **A manual mute and a manual unmute mean different things.** After an unmute, Hush goes back to work once content is steady. After a mute, it waits for you to unmute, because you asked for silence.
- **Chrome's Manifest V3 service workers can't capture media, and `tabCapture.capture()` there fails silently.** The popup gets a stream id, because it has the user's click; an offscreen document does the capturing.
- **Service workers are shut down when idle,** so connecting automatically at load isn't dependable. That's why Enable is a button.
- **`tabs.onUpdated` says who muted the tab** (`reason === "user"`). It beats polling for overrides.
- **`uvicorn` needs its `[standard]` extra for WebSockets.** Without it, `/ws` returns 404.
- **Stop uvicorn with `should_exit = True`.** Stopping its event loop raises an error partway through shutdown.
- **Qt's event loop swallows Ctrl+C.** A signal handler works only if something returns to Python regularly, hence the 200 ms timer.
