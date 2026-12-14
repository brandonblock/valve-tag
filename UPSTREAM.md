# Upstream relationship

valve-tag is a hard fork. This file records where the code came from, how
upstream changes reach us, and which files still track upstream byte for
byte.

## Basis

The tree was imported from the lanetag-klipper fork at its main commit
`747e4c0`, which itself sits on DIEHARDave/lanetag-klipper v0.12.1
(`c381395`) and carries, in order: the ACR1552U no-U product-string detect
fix, the qidi platform (Valve Oil external spool), the qidi installer
family, and the NFC_CLEAR/lifecycle work. Upstream repository:
https://github.com/DIEHARDave/lanetag-klipper (add it as the `upstream`
remote when picking; the pick helper fetches on demand).

## Cherry-pick policy

Upstream commits reach this tree only as cherry-picks, never merges. A
daily watcher logs upstream commits with a note on which ones touch our
surface. A pick applies through the path/name rewrite map (the post-rename
tree keeps different paths from upstream), then gates on the test suite
before it can land. Picks judged unwanted, or adaptations beyond the
mechanical rewrite, are recorded in this file's ledger below.

## The frozen ratchet

Upstream-derived files stay byte-identical to upstream so a pick touching
them applies verbatim. The frozen set is enumerated in `pyproject.toml`
(`[tool.ruff] extend-exclude`, mirrored under `[tool.basedpyright]
exclude`); format, lint and type checks skip exactly those files.

The rule: refactoring a function inside a frozen file unfreezes the whole
file. Remove it from both exclusion lists, bring it fully clean under
format + lint + types, and add a line to the ledger below. From that point
upstream picks touching the file adapt through the rewrite map instead of
applying verbatim, which is the accepted cost of ownership.

Deleting a frozen file (the vendor-platform strip) needs no unfreeze step.

## Ledger

- 2026-12-14: unfroze the two root migration stubs (`ff_nfc.py`,
  `lanetag_klipper.py`). They are 36-line pre-v0.12 compatibility shims the
  strip series deletes or replaces anyway, upstream has no reason to touch
  them again, and excluding them by basename would have shadowed our own
  `qidi/lanetag_klipper.py` from every check.
