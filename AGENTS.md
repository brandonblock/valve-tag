# Agent instructions (valve-tag)

A hard fork of lanetag-klipper stripped to one purpose: spool-tag support
for Valve Oil printers (QIDI Max 4). Upstream DIEHARDave/lanetag-klipper
arrives only as cherry-picks; read `UPSTREAM.md` before touching anything
under `python/`.

## Tooling

- Python runs through `uv`: `uv sync` builds `.venv` from the lockfile;
  `make check` runs the gate (ruff format --check, ruff check,
  basedpyright, pytest). `make hooks` wires the repo-local pre-commit hook
  (`core.hooksPath .githooks`), which refuses direct commits on `main`.
- Lint set: `E,F,W,I,UP,B,SIM`, line length 100, target `py38` (the oldest
  Python the tree still documents). New or refactored functions carry type
  hints; basedpyright runs in basic mode over everything not frozen.
- The frozen ratchet: files listed in `pyproject.toml`'s exclusion lists
  are upstream-derived and stay byte-identical for verbatim cherry-picks;
  they are skipped by format, lint and types. Refactoring a function in a
  frozen file unfreezes the file: drop it from both lists, make the whole
  file clean, and record it in `UPSTREAM.md`'s ledger. Deleting a frozen
  file needs no unfreeze.

## Working rules

- Commits are atomic; each lands on a `feature/*` branch as a draft PR;
  the human merges. Never commit on `main`.
- The printer deploys through `qidi/install.sh` + `qidi/reconcile.sh`
  only; install scripts run against `tests/test_qidi_install.py`'s sandbox
  (`VALVETAG_SANDBOX=1`) and any printer-side change is phase-gated on
  owner sign-off with sidecar backups and a one-command rollback ready.
- New content stays free of house, shop and personal-life specifics (no
  addresses, hostnames, device identifiers, family or shop references).
