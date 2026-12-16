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
surface. A pick applies through the path/name rewrite map (the tree now
carries the valvetag name: paths `python/lanetag/` -> `python/valvetag/`,
the section `[lanetag_klipper]` -> `[valvetag]`, the extras entry
`qidi/lanetag_klipper.py` -> `qidi/valvetag.py`, and the config/unit/udev
file names; wire keys like the `lanetag_*` lane_data and saved-variable
keys and the `lanetag` log channel are kept), then gates on the test
suite before it can land. Picks judged unwanted, or adaptations beyond
the mechanical rewrite, are recorded in this file's ledger below.

## The frozen ratchet

Upstream-derived files stay byte-identical to upstream so a pick touching
them applies verbatim. The exempt set is enumerated in `pyproject.toml`
(`[tool.ruff] extend-exclude`, mirrored under `[tool.basedpyright]
exclude`); format, lint and type checks skip exactly those files. A file
leaves the exempt set only when we deliberately bring it fully clean under
format + lint + types (the ratchet: refactor it and own it whole).

Between those states sits a third: a small deliberate divergence in an
exempt file (the default platform name in `klipper_plugin.py`, recorded
below). The file carrying it stays exempt from the style gate, the
divergence is recorded in the ledger, and cherry-pick classification does
not trust the list: `tools/upstream_pick.py` classifies each touched file
against the rewrite map and compares git blobs against the upstream
parent, so whether a pick applies verbatim or onto a diverged (ledgered)
copy is detected mechanically rather than assumed away.

Deleting an exempt file (the vendor-platform strip) needs no unfreeze step.

## Ledger

- 2026-12-14: unfroze the two root migration stubs (`ff_nfc.py`,
  `lanetag_klipper.py`). They are 36-line pre-v0.12 compatibility shims the
  strip series deletes or replaces anyway, upstream has no reason to touch
  them again, and excluding them by basename would have shadowed our own
  `qidi/lanetag_klipper.py` from every check.
- 2026-12-14 (vendor strip): registry rewrote to klipper+qidi only
  (`platforms/__init__.py`), package docstring to the qidi scope
  (`python/lanetag/__init__.py`), the default platform name changed from
  the now-deleted "zmod" to "klipper" (`klipper_plugin.py`, two lines —
  the file was unfrozen in the same series and is gate-clean since; the
  two-line divergence stands, this ledger records it), README trimmed of
  the five vendor install sections, and the seven trim test files
  re-homed off the deleted platforms
  (plugin/lane_tags/remote/pa_setup/pressure_advance/rename suites
  trimmed or retargeted to the klipper platform).
- 2026-12-15 (QR/camera drop): `tag.py` lost `TECH_CAMERA` and `KIND_QR`
  (constants only the deleted camera/qr modules and their plugin wiring
  referenced) and the QR line in the Tag docstring; `ndef.py` lost
  `text_records()`, the `_URI` regex, the `re` import and the `KIND_QR`
  branch of `tag_records()` (the QR-text-through-ndef pipeline), plus the
  QR parenthetical in its `lane_tags.py` status docstring. The files stay
  style-exempt; these deletions join `tag.py`'s existing describe()
  trim as recorded divergences. No consumer remains: nothing constructs
  a `camera`/`qr` kind tag anymore.
- 2026-12-15 (open-standards decoders): the vendor MIFARE decoders left —
  `vendors.py` is now the TigerTag decoder only (byte-identical TigerTag
  section, new header), `crypto.py` is deleted (left the exemption lists by
  deletion), and `decoders/__init__.py` lost the vendor registry entries,
  the keyset providers, and the vendor branch of `mifare_keysets` (custom
  `mifare_keys` only; the factory/MAD/NDEF default keys in
  `readers/base.py` still open generic NDEF tags). `tag_writer.refusal`
  dropped the vendor roll-call, `tools/nfc_scan.py`'s `--key` flag now
  feeds `extra_mifare_keys` (was the dropped vendor-key options), and
  `tests/test_decoders.py` lost the crypto/vendor suites (TigerTag suite
  kept, keysets re-keyed to custom). No consumer of the vendor key
  options remains: `_vendor_settings` became `_key_settings`
  (gate-clean file, no ledger needed for it).
- 2026-12-15 (leftover cleanup): prose and orphan sweeps in exempt files,
  each a divergence this entry records. `tag.py` lost the orphaned
  `KIND_UNKNOWN` constant and its "Bambu" comment examples (the sector
  key-set name example is now "custom"); `ndef.py` lost the orphaned
  `TNF_EXTERNAL`; `readers/base.py` reworded the two comments that
  justified read floors and the sector-1 reorder by the removed vendor
  formats; `tag_writer.py`'s refusal message now lists Spoolman (matching
  `OVERWRITABLE`) and its docstring names `plan()` (no `image()` exists);
  `tests/test_tag_writer.py`'s refusal fixture uses the kept "TigerTag"
  format name instead of a removed vendor name. The gate-clean files
  touched in the same pass (transport docstrings, `_active_spool` dead
  stores, dead slots keys) need no ledger entry.
- 2026-12-15 (valvetag rename): the fork carries its own name. Paths
  `python/lanetag/` -> `python/valvetag/`, section `[lanetag_klipper]` ->
  `[valvetag]`, extras entry `qidi/lanetag_klipper.py` -> `qidi/valvetag.py`
  (the section name names the extras file, so the entry file must be
  `valvetag.py`), `valvetag.cfg`, `qidi/valvetag.conf`,
  `qidi/99-valvetag.rules`, `qidi/valvetag-qidi-reconcile.service`; the
  core class is `ValvetagKlipper`; `LANETAG_*` installer envs are now
  `VALVETAG_*`; the Moonraker entry's origin is an `@ORIGIN_URL@`
  placeholder substituted from the clone at render. Kept as wire surface:
  the `lanetag_*` lane_data and saved-variable keys, the `lanetag` log
  channel (`LOGGER_NAME` in names.py, deliberately not derived from
  NAME), and the ff_nfc object alias. `lanetag_klipper` joined
  `LEGACY_NAMES` so an upstream-era install's section settings merge into
  `[valvetag]`, and the shell pass (common.sh add_includes,
  reconcile.sh, uninstall.sh) rewrites and tears down both older name
  generations. The exempt files keep upstream formatting: their string
  edits (log prefixes, docstrings, fixture names) are divergences this
  entry records.
