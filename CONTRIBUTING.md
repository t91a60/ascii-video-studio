# Contributing to ASCII Video Studio

Thanks for your interest! Bug reports, ideas and pull requests are welcome. By contributing you agree that your
contribution is licensed under the project's license, **GPL-3.0-or-later** (see [LICENSE](LICENSE)). Please follow the
[Code of Conduct](CODE_OF_CONDUCT.md). Security problems: see [SECURITY.md](SECURITY.md) (do not open a public issue).

## Getting started

```bash
git clone https://github.com/t91a60/ascii-video-studio.git
cd ascii-video-studio
python -m venv .venv
.venv\Scripts\activate                 # Linux/macOS: source .venv/bin/activate
pip install --require-hashes --upgrade -r requirements-pip.txt
pip install --require-hashes -r requirements-dev.txt     # no pygame wheel for your Python? use requirements-dev-ce.txt
```

Python 3.11+ is recommended; 3.9+ must keep working (CI runs 3.9, 3.12 and 3.13 on Linux and Windows).

## Before you open a pull request

```bash
ruff check . && ruff format --check .      # style (line length 120, Python 3.9 target)
python -m pytest -q                        # headless: SDL dummy driver + Qt "offscreen"
python ascii_video.py --selftest
python ascii_gui.py --selftest
```

- Keep changes focused; add or update tests (a regression test should fail without your fix).
- Rendering output must stay **byte-identical** between the CLI and the GUI for the same settings.
- Keep input validation, size limits and the "no shell, `file:`-only ffmpeg" rules intact.
- Windows matters: no `*`/`:` in test file names, `.bat` files keep CRLF line endings.
- Update `README.md` and `CHANGELOG.md` (under *Unreleased*) when behaviour changes.
- Commit/PR titles: short and imperative, ideally [Conventional Commits](https://www.conventionalcommits.org/)
  (`feat:`, `fix:`, `docs:`, `ci:`, `test:`, `chore:`).

## Dependencies and lock files

Edit the human-written `requirements*.in` files, then regenerate **all** hash-locked `requirements*.txt` files and commit
both together (never hand-edit a lock file):

```bash
python scripts/lock.py            # keep pins, resolve new packages
python scripts/lock.py --upgrade  # bump everything allowed by the .in ranges
python scripts/lock.py --check    # fail if a lock is stale
```

`uv` is required for bit-identical locks. Keep `requirements.in` and `requirements-ce.in` in sync.

## GitHub Actions

Pin every action to a full commit SHA with a `# vX.Y.Z` comment, keep `permissions:` minimal, and never interpolate
untrusted `${{ ... }}` values directly into `run:` scripts. Job names of the CI matrix are required status checks of the
`main` ruleset - renaming them means updating the ruleset.

## Pull requests and releases

`main` is protected: changes go through a pull request with green CI and resolved conversations (the maintainer can
bypass in emergencies). Dependabot PRs are reviewed and merged by the maintainer. Releases are cut by the manual
**release** workflow (Actions → *release* → *Run workflow*, tag `vX.Y.Z`, notes in `.github/release-notes/vX.Y.Z.md`).

## AI code review (CodeRabbit)

The repo ships a [`.coderabbit.yaml`](.coderabbit.yaml). CodeRabbit reviews non-draft PRs against `main` once the
CodeRabbit GitHub App is installed on the repository. You can chat with it in PR comments (`@coderabbitai ...`).

### Validating `.coderabbit.yaml`

```bash
curl -sSLo /tmp/schema.v2.json https://coderabbit.ai/integrations/schema.v2.json
pip install jsonschema pyyaml
python -c "import json,yaml,jsonschema as j; j.validate(yaml.safe_load(open('.coderabbit.yaml')), json.load(open('/tmp/schema.v2.json')))"
```
