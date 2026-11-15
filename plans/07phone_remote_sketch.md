# Introduction

Monitoring works well, but when the classifier makes a mistake, fixing it is a pain. My hands are usually busy (cooking, etc.) and I'm often not at the laptop. Right now fixing a mistake means three clicks behind a tiny extension icon to unmute, then switching over to the Hush GUI to find the right frames and relabel them. All of that is impossible to do while I'm also trying to listen to the content I actually want to watch.

I want a phone remote: a web page served by the app that I can open on my phone over my home Wi-Fi. v1 had something like this (see `01core_notes.md`), but it was mostly a frame grid. This time the focus is on fixing the two common mistakes with as few taps as possible.

# Mistake 1: wrong mute

The common case is athlete bios. Some scene in a bio looks like an ad, so Hush mutes during that scene and then swaps back to content. It's not unreasonable behavior, but it's annoying. Often Hush has already unmuted on its own by the time I react.

I want a big, easy-to-hit button that means "your last mute was a mistake, correct it."

* If it's still muted, unmute (and don't immediately re-mute, same as when I unmute manually).
* Relabel the frames that caused the mistaken mute as content. That's the run of ad-predicted frames that triggered the mute, through to the unmute (or now, if it's still muted).
* The labels go straight into the database like any other correction. I don't want a separate review step to remember to manage.
* Hitting it twice shouldn't do anything extra.

This can go wrong. If the mistake comes at the end of a bio that runs into a real ad and I'm slow, I could relabel the wrong frames. So the phone should show me what was just relabeled so I can double check it, and give me an undo.

# Mistake 2: missed ad

The most common cause is a new ad the model has never seen. Today I label a bunch of frames as ad and train a new model. I'd like to do that with far fewer clicks, from the phone.

The affordance I want is something like "all frames from here to here are ad. Mark them as such and retrain."

The phone has very limited real estate, so I'm worried about how easy it will be to locate the right frames. A grid of tiny thumbnails is probably the wrong tool. Since I'm watching live, maybe the bracketing can be done by time: a "missed ad" button that mutes and starts a range, an "ad over" button that ends it, and then a big view of the first and last frames so I can nudge the boundaries a frame at a time. New ads tend to repeat, so I don't need every frame, just enough clean ones from the middle.

Marking and retraining should probably be separate. One ad break often has several new spots, so I'd mark two or three and then retrain once.

When retraining finishes, just switch to the new model. Show me its AUC next to the old model's. If it's worse, I can roll back from the model browser on the laptop.

Retraining in the middle of a game means hot-swapping the model, which I already do today in exactly this case. It needs to work correctly: no resetting the mute state, no freezing the app (see the open item in `STATUS.md`).

# Other stuff on the page

* Current status (live / muted / override / paused). Is it muted right now? That's the first thing I'd look at.
* A grid of recent frames, newest first, colored by label, as a fallback for fixing one frame at a time.
* Pause/resume, tucked out of the way.

Recent history is only about 80 seconds right now. That's probably too short for bracketing an ad if I'm slow to notice. A few minutes seems better.

# Security

The app's existing server only listens on localhost, and it should stay that way. The phone page should be a separate listener that's opt-in, so nothing on the Wi-Fi can send frames or drive the extension. No authentication is fine for my home network.

## Guessing where the missed ad started

I usually catch a missed ad pretty quickly, so the start is probably within the last minute or so. Rather than a fixed lookback, I'd like Hush to guess the start from the frames themselves.

The classifier's own predictions aren't much help here: it missed the ad precisely because it thought those frames were content. But game footage looks very same-y, and an unseen ad that fools the classifier will probably still look visually different from the game. So look at the CLIP features of recent frames and find the point that best splits them into "looks like the game" and "looks like something else". Ads cut between scenes a lot, so this has to compare segments, not neighboring frames.

* Cap how far back it looks.
* If there's no clear change point, fall back to a fixed default (maybe 10 seconds).
* It's only a starting guess. I'll still see the start frame big and can nudge it.
* Log the guessed boundary next to where I end up putting it, so we can tell after a few ad breaks whether the guess is any good.
