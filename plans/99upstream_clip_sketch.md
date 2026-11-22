# Upstream CLIP

`pyproject.toml` pins `setuptools<82`. That's a stopgap: the pin exists only so that CLIP can still import.

## Why the pin exists

The `openai-clip` package on PyPI (1.0.1, no project links) is an unofficial snapshot of OpenAI's CLIP repository. Its `clip/clip.py` does `from pkg_resources import packaging`, just to compare torch version numbers. setuptools removed `pkg_resources` in 82.0.0; 81.0.0 still has it. Without the pin, a fresh `setup.sh` install fails with `ModuleNotFoundError: No module named 'pkg_resources'` as soon as CLIP is loaded.

Upstream fixed this in June 2024: openai/CLIP commit `dcba3cb2`, "import packaging to be compatible with setuptools==70.0.0" (#449). The PyPI snapshot was never updated.

## Options for a real fix

1. **Depend on upstream at a pinned commit** (preferred):
   `"clip @ git+https://github.com/openai/CLIP.git@d05afc436d78f1c48dc0dbf8e5980a9d471f35f6"` (the `main` head as of 2026-03-25), and drop the setuptools pin.
   - Same code and ViT-B/32 weights, so features are identical and trained models keep working.
   - Hatchling needs `[tool.hatch.metadata] allow-direct-references = true`.
   - Installing needs git (the Xcode command line tools, already needed for `Hush.app`).
   - Verify with a fresh `setup.sh`-style install.
2. **Switch to `open_clip_torch`** with OpenAI weights. It's maintained and on PyPI, but the code that computes features is different. Before switching, show that its features match today's closely enough that existing trained models still work.

## Related gotcha

`uv run` syncs `.venv` to `pyproject.toml`: it removes undeclared packages, upgrades others, and writes a `uv.lock`. That's how this was found. Run things as the README does, with `.venv/bin/python -m …`.
