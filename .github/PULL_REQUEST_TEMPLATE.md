## What and why

<!-- What does this PR change and why? Link issues: "Fixes #123". -->

## How was it tested?

- [ ] `ruff check . && ruff format --check .`
- [ ] `python -m pytest -q`
- [ ] `python ascii_video.py --selftest` / `python ascii_gui.py --selftest` (if relevant)
- [ ] Tried by hand on: <!-- Windows / Linux, Python version -->

## Checklist

- [ ] Tests added or updated (a regression test fails without the fix)
- [ ] CLI and GUI output stay byte-identical for the same settings
- [ ] Dependencies changed? `requirements*.in` **and** the hash-locked `requirements*.txt` regenerated (`python scripts/lock.py`)
- [ ] Workflows changed? Actions pinned to commit SHAs, minimal `permissions:`
- [ ] `README.md` / `CHANGELOG.md` updated if behaviour changed
- [ ] I agree my contribution is licensed under GPL-3.0-or-later

## Screenshots / output (optional)
