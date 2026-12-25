# Modernize (v1.1) — Notes

What we learned. The full build diary is this file at `5ded144`.

## Glad we did

- **The mute state machine returns actions instead of performing them.** `MuteFSM` says `'mute'` or `'unmute'` and touches nothing, so its tests need no mocks. It outlived a complete rewrite of the app around it.
- **Feature vectors live in SQLite, one row per frame and extractor.** The old file cache was keyed on the number of labeled frames, so adding one label re-extracted everything. Starting over instead of migrating it took about 25 s for 1,177 images.

## Wish we'd done differently

- **Made `paused` public from the start.** Reading `fsm._paused` from outside looked harmless; by feature 08 the app did it in five places.

## Remember

- **Check the architecture of Homebrew and Python on a migrated Mac.** An x86_64 Homebrew carried over from an Intel laptop ran everything under Rosetta, and torch had no arm64 wheels to offer. The native one is in `/opt/homebrew`.
- **AUC moves by about 0.01 between runs on much the same data** (0.993, 0.986, 0.983 across these changes). Don't read a difference that small as better or worse.
- **SQLite doesn't enforce the features table's foreign key** (`PRAGMA foreign_keys` is off). An orphaned row is harmless.
