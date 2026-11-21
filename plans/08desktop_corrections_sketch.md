# Introduction

The phone remote (feature 07) turned out to be the best way to fix the monitor's mistakes: one tap for a wrong mute, a quick bracket for a missed ad, and a one-click retrain. But it's silly that this only exists on the phone. When I'm at the laptop I should be able to do the same things just as quickly, without picking up my phone.

The logic already exists in the app (the phone just calls it), so this is mostly about putting the same actions into the desktop's Monitor mode.

# What I want

In the Monitor mode header, next to Pause:

* **Wrong mute.** Same as the phone: unmute if still muted, and mark the frames behind the last mute as content. Disabled when there's nothing to fix.
* **Missed ad.** Mutes and starts a range. While the ad is playing, the button becomes **Ad over**.
* **Retrain.** One click, trains in the background, and switches to the new model when it's done, just like the phone. The existing Train Model dialog stays for when I want the full options and report.

My hands are often busy, so keyboard shortcuts too: something like W for wrong mute and M for missed ad (A/C/N/X are already taken by labels), and Ctrl+Z to undo the last correction in Monitor mode, which doesn't work there today.

## Bracketing on the desktop

On the phone, bracketing needed a special panel because the screen is small. The desktop grid already shows lots of frames at once and already does range selection with shift-click. So on the desktop, Missed ad should just pre-select Hush's guess at the ad's frames in the grid. I adjust the selection by clicking and shift-clicking, then press A to mark it, the same way labeling works today.

If I start a missed-ad range on one device, the other should show it too. It's the same range.

## The grid holds still while I'm selecting

Today the live grid keeps moving: new frames fill the top row, and every time a row fills, everything shifts down a row. Trying to click or shift-click a frame that keeps moving is hard. This already bites when relabeling, and it would make bracketing on the desktop miserable.

So while anything is selected, the desktop grid should stop redrawing. Monitoring carries on underneath: frames are still classified, Hush still mutes and unmutes, and the phone stays live. The header should make it obvious that the display is paused, something like "Display paused · 6 new frames · Esc to resume". Pressing Esc clears the selection and the grid catches up.

If the display stays paused so long that a frame on screen is about to age out of the history (a few minutes), just resume rather than show frames that are gone.

## Selection sticks after relabeling

A small thing to fix while I'm at it: when I select frames and relabel them, the selection goes away. It should stay, so I can check the result or change my mind. Esc deselects everything (and, per above, resumes the display).

In Training Data mode with a filter like "Unlabeled", relabeled frames drop out of view. They shouldn't stay selected invisibly, because the next keypress would relabel frames I can't see. Keep only the frames that are still visible.

## Feedback

The status bar should tell me what just happened ("Marked 7 frames as content · Ctrl+Z to undo"), show training progress, and show the active model with its AUC.

# Not needed

The phone's full-screen frame viewer. The desktop's zoom window already does that job.
