# Introduction

The app mixes up three different things:

1. **Monitoring.** Applying the model to frames from the extension and muting and unmuting.
2. **Bulk capture.** Saving lots of frames to label later, which is how I bootstrapped and how I'd teach Hush a new kind of content.
3. **Reviewing training data.** Browsing the saved frames, labeling them, and hunting for mislabels.

Today they're two modes behind a "Live Monitoring | Training Data" toggle. Training Data does both bulk capture and reviewing, and switching to it quietly shuts monitoring down. The one Pause button means "pause monitoring" in one mode and "start or stop bulk capture" in the other. Models and Settings are buttons in the same header, even though they're just windows.

They split by what they need. Monitoring and bulk capture both use the frames coming from the extension. Reviewing doesn't touch them at all; it only needs the database. So I want the main window to own the frames from the extension, and reviewing to get its own window that I can open any time, including in the middle of a game.

# What I want

## The main window: two switches

The main window is the monitor: the status, the controls bar, and the grid. The "Live Monitoring | Training Data" toggle goes away. Its header has two switches where the Pause button is now:

* **Auto mute** (on / off). Whether Hush applies the model and mutes and unmutes. This is today's Pause / Resume. It's unavailable until there's a model.
* **Bulk capture** (on / off). Whether Hush also saves one unlabeled frame every N seconds for labeling later. N is a setting, 7 by default like today's bulk capture interval.

The frames I label or correct are saved whether or not Bulk capture is on. Bulk capture only adds the sampled frames on top.

The extension sends frames while either switch is on, at whichever interval is faster.

How I'd use them:

* **No model yet:** Auto mute isn't available, and Bulk capture is on. That's bootstrapping.
* **Normal use:** Auto mute on, Bulk capture off.
* **Teaching Hush something new,** like a new sport: Bulk capture on, and probably Auto mute off so the old model doesn't mute things it doesn't understand.
* **Both on:** monitoring a real game and saving fresh examples from it.

Bulk capture writes a lot, so it has to be obvious when it's on. While it is, the header says so, something like "Bulk capturing · 312 frames".

## The Review window

Everything Training Data mode does today except capturing moves to its own window: the grid of saved frames, the filters, search, labeling and deleting, the zoom view, and "Suspicious first". It works from the database alone, so it doesn't stop or change monitoring. I can label last week's frames during a game.

Frames saved by Bulk capture show up there for labeling.

## Menus

Settings and Models are windows, so they move to the menu bar, along with Review:

* **Hush** menu: Settings… (⌘,), as today.
* **Window** menu: Review, Models.

Auto mute and Bulk capture should be in a menu too, with keyboard shortcuts, so they're easy to find and quick to flip.

## Nothing breaks

An existing `hush.db`, its frames and labels, and trained models keep working. The README changes to match.

# Not needed

* **Better tools for finding mislabeled frames.** That's the next thing I want to work on, once the Review window exists to put them in. This feature only moves "Suspicious first" into the new window.
* **Saving the frames the model is unsure about** instead of every Nth frame. Maybe later.
* **Recording the model's prediction with each bulk-captured frame.** Possibly useful when reviewing; it can wait for the training data quality work.
* **Bulk capture or reviewing on the phone.** Its Pause button just becomes the Auto mute switch.
