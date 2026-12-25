# Desktop Corrections — Notes

What we learned. The full build diary is this file at `5ded144`.

## Glad we did

- **Gave the mute state one name** (`MuteMode`) instead of several flags, and derived the bar and header from it in pure functions (`monitor_bar.py`). It came after a real bug: Wrong mute → Missed ad → Ad over left the header on OVERRIDE with no explanation and no way out, because there are two kinds of override and the bar knew about one. Tests now check each rule over every combination of states, and putting the old bug back fails two of them.
- **One door for every correction** (`_run_correction`), whether from a button, a key or the phone, so the desktop and the phone can't disagree.
- **Reproduced each bug in a test before fixing it.** Drags that stopped early had no clear repro by hand. The test showed the cause: a frame arriving mid-drag rebuilt the grid and deleted the tile receiving the mouse.
- **Checked with real mouse events and filmstrips of screenshots,** not only calls to the handlers. That caught the strip widening the window without end, and old thumbnails piling up in it.

## Decisions, and why

- **The grid holds still while frames are selected,** so they don't move from under you. A strip above it shows that monitoring goes on.
- **Labeling releases the selection.** The sketch had it stay, but in use the grid then sat frozen until Esc. Review doesn't freeze, so there the selection stays.
- **While a missed ad plays, the grid keeps running.** The first version froze it, which hid a range that kept growing, so A marked frames you'd never seen. Now each new frame joins the selection, and the grid holds with the whole ad in view at Ad over.
- **Selection follows the standard Mac rules everywhere.** We tried a special rule for missed ads (a click moves the nearer edge) and dropped it for click, shift-click and drag. While the ad plays, a click in effect sets the start; John kept that, since setting it early is useful.
- **Selection is blue, apart from the prediction color.** Yellow read as one more prediction, and hid the real one.
- **Wrong mute holds the sound on until 30 s of content in a row** (`WRONG_MUTE_HOLD_S`). In athlete bios the prediction flips back and forth, and the ordinary override, which ends after 3 content frames, muted several times per bio. 30 s is a first guess; each override logs what's needed to tune it.
- **Wrong mute is offered only while Hush is muted, or within 5 s of it unmuting.** It used to stay lit for minutes after every correct mute, and a late press would start the 30 s override. John chose 5 s.
- **Missed ad is off while Hush has muted,** since then the ad wasn't missed. It stays on during an override, where it's the remedy for a real ad after a bio.
- **The bar uses the words the header uses** ("Cancel override") and says how long the override will last.

## Remember

- **Never rebuild the grid while the mouse is down on a tile.** That tile receives the drag's mouse moves. Restyle tiles in place, and put rebuilds off until release.
- **Key a live selection by frame, not path.** Labeling moves the file.
- **`deleteLater` waits for the event loop.** Take a widget out of its layout first, or it lingers on screen.
- **A widget that sizes itself to the window must not also set the window's width.** The strip needs a horizontal size policy of `Ignored`.
- **⌘ arrives from Qt on macOS as the Control modifier.**
- **A test can pass for the wrong reason.** Rows whose image files are missing get dropped, so an early test of filtering passed because the files didn't exist. Write real files.
- **Undoing a Wrong mute doesn't end its override.** At worst Hush stays unmuted until 30 s of content; Cancel override ends it.
