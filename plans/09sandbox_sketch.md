# Introduction

Testing the corrections in the real app is slow. To try Wrong mute I have to wait for Hush to mute something it shouldn't, and that might not happen all evening. To try Missed ad I need an ad the model doesn't know. And when I do get to exercise a feature, the frames I label and the models I train end up in my real `hush.db` and `models/`, mixed in with the real training data.

I want a sandbox: a way to run the app where I control what the "model" says, and nothing I do touches my real data.

# What I want

A `--sandbox` flag that does two things.

## Synthetic frames

In the sandbox, frames don't come from the extension. Hush makes them itself, on a timer, so I don't need Chrome, a game, or any video at all. Each frame is just text on a plain background showing what it is:

```
#42
true: content
predicted: ad
```

The frame number makes it easy to check things like "it marked 38–51". The true label lets me see at a glance whether a correction caught the right frames: after Wrong mute, every frame it relabeled should say `true: content / predicted: ad`.

A small sandbox bar has the controls:

* **True:** ad / content / neither. What the frame really is.
* **Predicted:** ad / content / neither. What the model says. This overrides the real classifier's prediction, so I can make Hush mute when it shouldn't (true content, predicted ad) or miss an ad (true ad, predicted content).
* **Frame rate.** So I don't have to wait 2 seconds a frame to get a mute.

Everything after the frame is made works exactly as usual: features, the mute logic, the grid, the phone remote, corrections, undo, and retrain. Content and ad frames look different, so the missed-ad start guess has a real change to find. If I flip True to ad partway through, I can check whether the guess lands on the right frame.

Retrain trains a model on pictures of text and switches to it. The new model's predictions are also overridden, but the whole retrain flow gets exercised, and that's the point.

## Nothing touches my real data

The sandbox writes its database, screenshots and trained models to a throwaway directory. It doesn't skip writing; everything runs the same as the real app, just somewhere else. It starts from my real active model, read-only, so feature extraction is real.

The sandbox database starts empty, so Retrain won't work until I've labeled enough sandbox frames. That's fine. I don't want to copy `hush.db`, because the copy would point at my real screenshots, and deleting frames in Training Data mode would delete them.

## Make it obvious

It should be impossible to mistake the sandbox for the real thing. The window title and the sandbox bar should say SANDBOX.

With no extension, muting is silent, so the window should show clearly when Hush is muted.

# Not needed

* Testing the extension's own frame path. That code isn't changing and gets used every day.
* A "use the real model's prediction" option. There's no reason to want one yet.
* Replaying recorded frames from real games.
