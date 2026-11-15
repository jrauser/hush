# Modernize (v1.1) — Notes

## v1.1: Python 3.13 + Dependency Upgrade (2026-03-29)

### Homebrew migration: x86_64 → arm64

The machine is Apple Silicon (M5 Pro) but had only the x86_64 Homebrew (`/usr/local`) carried over from a prior Intel laptop. All Python builds were x86_64 running under Rosetta, which meant PyTorch couldn't find `macosx_arm64` wheels. Installed native arm64 Homebrew at `/opt/homebrew` and added it to PATH ahead of `/usr/local`. The old x86_64 Homebrew remains in `/usr/local` — inert but harmless.

### Python 3.12 → 3.13

No code changes required. All six scripts (`capture.py`, `label.py`, `label_store.py`, `train.py`, `monitor.py`, `plot_roc.py`) work unmodified.

### Dependency version changes

| Package | Before | After |
|---------|--------|-------|
| Python | 3.12.12 (x86_64) | 3.13.12 (arm64) |
| torch | 2.2.2 | 2.11.0 |
| torchvision | 0.17.2 | 0.26.0 |
| numpy | 1.26.4 | 2.4.4 |
| scikit-learn | 1.8.0 | 1.8.0 |
| Pillow | 12.1.1 | 12.1.1 |
| matplotlib | (installed but unlisted) | 3.10.8 |

### requirements.txt changes

- `torch>=2.0,<2.5` → `torch>=2.5` (upper bound removed; Apple Silicon has wheels for all recent versions)
- `torchvision>=0.15,<0.20` → `torchvision>=0.20`
- `numpy>=1.24,<2` → `numpy>=2.0` (torch 2.5+ supports numpy 2.x)
- Added `matplotlib>=3.8` (was missing; used by `plot_roc.py`)

### Model and feature cache compatibility

The existing `models/classifier.joblib` (trained under numpy 1.26.4) loaded successfully under numpy 2.4.4. The feature cache (`feature_cache/`) also loaded without issues. Retraining produced comparable CV metrics (AUC 0.986 vs. prior 0.993 — within normal fold variance).

---

## Package Layout and MuteFSM Extraction (v1.1)

### src/ layout

Moved all source into `src/hush/` with `pyproject.toml`. The restructure required no code changes beyond updating `from label_store import` → `from hush.label_store import` in four files. Everything else — tkinter, subprocess calls, relative file paths for screenshots/models/DB — worked as-is because those paths are resolved at runtime from the working directory, not relative to the module.

### MuteFSM: returns actions, doesn't perform them

The mute state machine was extracted from `MonitorApp` into a standalone class that takes `(pred_label, user_unmuted)` and returns `'mute'`, `'unmute'`, or `None`. It never calls `osascript`, never checks system volume, never touches tkinter. `MonitorApp._on_new_frame()` does the override detection (reading system mute state) and passes the result in, then acts on whatever the FSM returns.

This made the FSM fully testable with zero mocks — 15 tests covering all edge cases run in <1ms.

One minor wart: `MonitorApp` accesses `self._fsm._paused` (a private attribute) to check pause state in the capture loop and header rendering. Adding a `@property` felt like ceremony for an internal collaborator, but if `MuteFSM` ever gets used elsewhere this should be cleaned up.

---

## Feature Vectors in SQLite (v1.1)

Replaced the flat-file feature cache (`feature_cache/`) with a `features` table in the existing SQLite database. The old cache was keyed by `(extractor_name, sample_count)` with a full path-list comparison — adding or removing one label changed the count and invalidated the entire cache, forcing re-extraction of all images.

### Schema

```sql
CREATE TABLE features (
    screenshot_id  INTEGER NOT NULL REFERENCES screenshots(id),
    extractor      TEXT NOT NULL,
    vector         BLOB NOT NULL,
    PRIMARY KEY (screenshot_id, extractor)
);
```

### Design decisions

**BLOB over `.npy` format.** Vectors are stored as raw bytes via `ndarray.tobytes()` / `np.frombuffer()`. No numpy version-specific headers, no file format to parse. 8,192 bytes per row (2048 × float32).

**No automatic migration.** First run after the change extracted all 1,177 images from scratch (~25s on MPS) rather than parsing old cache files. The old cache was already fragile, so there was nothing worth preserving.

**INSERT OR REPLACE for upserts.** If a feature vector is re-extracted (e.g. after switching extractor versions), the new vector silently replaces the old one via the composite primary key.

**No FK enforcement.** SQLite doesn't enforce `REFERENCES` without `PRAGMA foreign_keys = ON`. Orphan feature rows from deleted screenshots waste negligible space and are invisible to queries (which always filter by requested IDs).

### CV metrics after migration

Comparable to prior run (AUC 0.983 vs. 0.986) — within normal fold variance. The feature vectors round-trip through BLOB serialization without loss.
