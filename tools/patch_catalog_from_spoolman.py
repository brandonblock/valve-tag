#!/usr/bin/env python3
"""Propose additive filament-catalog entries derived from Spoolman's fleet.

READ-ONLY by default: without --apply nothing is written anywhere. The tool
fetches the live catalog(s) and Spoolman's filaments, finds fleet materials
the catalog cannot express (no entry with that type), and proposes new
entries cloned from the nearest Generic template so the schema matches
field-for-field. With --vendor-variants, fleet (vendor, material) pairs of
materials the catalog already knows also get their own entries ("SUNLU
PETG" beside Generic PETG). Multi-word vendors get a split-safe label in
the entry key ("3D-Fuel PCTG": the Client renders the key as first token =
brand, rest = type) while filament_vendor keeps the true vendor string.
--rename swaps an existing entry's key, keeping every field. --apply
installs the additions: a first-run
backup beside
each catalog file, additive-only asserted before and after the write, and
the stock serialization (indent-2, trailing newline). After an apply,
restart klippy when idle; the touchscreen list follows klippy state.

Targets: --nozzle selects which filament-<n>.json files receive the entries
(default 0.4). With --host the files are patched over ssh; with --catalog
the named local file and its --nozzle siblings are patched in place, which
is how an apply gets rehearsed offline before touching the printer.

Additive-only invariant, asserted per file before output and after apply:
every existing key keeps its exact value; proposals only add new keys.
Re-running after an apply proposes nothing (materials become representable).
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import subprocess
import urllib.request
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PRINTER = ""  # no default target: pass --host, or run locally with --catalog
CATALOG_DIR = "/home/qidi/QIDI_Client/resource/filament_config"
SPOOLMAN = "http://127.0.0.1:7912/api"
BACKUP_SUFFIX = ".pre-valvetag"

# A catalog maps display names to entries; an entry maps field names to
# whatever the QIDI schema holds there (strings, ints, lists).
Entry = dict[str, Any]
Catalog = dict[str, Entry]

# Fleet materials the catalog lacks -> the Generic entry to clone. Materials
# with no sane neighbor must NOT be patched (wrong preheat beats missing);
# they stay warn-only in the resolver. --alias extends this map per run.
TEMPLATE_ALIASES = {
    "PCTG": "PETG",
    "ASA": "ABS",
    "PET-CF": "PETG",
    "HIPS": "ABS",
}


def csv_args(values: list[str] | None, default: str) -> list[str]:
    """Flatten repeated, comma-separated flags into one list."""
    out = []
    for chunk in values or [default]:
        out.extend(part.strip() for part in chunk.split(",") if part.strip())
    return out


def parse_pairs(pairs: list[str], flag: str) -> dict[str, str]:
    """Parse repeated KEY=VALUE flags into a dict (uppercased)."""
    out = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise SystemExit(f"{flag} must be KEY=VALUE, got {pair!r}")
        out[key.strip().upper()] = value.strip().upper()
    return out


def parse_renames(pairs: list[str]) -> list[tuple[str, str]]:
    """Parse repeated OLD=NEW flags into (old, new) key renames."""
    out = []
    for pair in pairs:
        old, sep, new = pair.partition("=")
        if not sep or not old.strip() or not new.strip():
            raise SystemExit(f"--rename must be OLD=NEW, got {pair!r}")
        out.append((old.strip(), new.strip()))
    return out


def apply_renames(entries: Catalog, renames: list[tuple[str, str]]) -> Catalog:
    """Swap keys (values untouched). Renames whose old key is absent are
    no-ops here; callers validate sources against the primary catalog."""
    out = dict(entries)
    for old, new in renames:
        if old not in out or old == new:
            continue
        if new in out:
            raise SystemExit(f"rename collides: {new!r} already exists")
        out[new] = out.pop(old)
    return out


def target_paths(nozzles: list[str], catalog: str) -> list[str]:
    """Catalog files to patch, in order; the first is the template source."""
    if catalog:
        base = Path(catalog).parent
        return [str(base / f"filament-{n}.json") for n in nozzles]
    return [f"{CATALOG_DIR}/filament-{n}.json" for n in nozzles]


def fetch_catalog(host: str, path: str) -> Catalog:
    """Read one catalog: from a local file when host is "", else over ssh."""
    if not host:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    out = subprocess.run(
        [
            "ssh",
            "-F",
            "/dev/null",
            "-o",
            "BatchMode=yes",
            host,
            f"python3 -c \"import json;print(json.dumps(json.load(open('{path}'))))\"",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    return json.loads(out)


def write_catalog(host: str, path: str, body: str) -> str:
    """Write one catalog with a first-run backup; host "" means local file."""
    backup = str(path) + BACKUP_SUFFIX
    if not host:
        if not Path(backup).exists():
            shutil.copy2(path, backup)
        Path(path).write_text(body, encoding="utf-8")
        return backup
    subprocess.run(
        [
            "ssh",
            "-F",
            "/dev/null",
            "-o",
            "BatchMode=yes",
            host,
            f"[ -f {backup} ] || cp -a {path} {backup}; cat > {path}",
        ],
        input=body.encode(),
        timeout=30,
        check=True,
    )
    return backup


def fetch_filaments(base: str) -> list[Entry]:
    with urllib.request.urlopen(base + "/v1/filament", timeout=15) as response:
        filaments = json.load(response)
    if isinstance(filaments, dict):
        filaments = filaments.get("filaments", [])
    return filaments


def used_numbers(entries: Iterable[Entry], letter: str) -> set[int]:
    """Numeric suffixes of QF<letter><nn> ids already taken."""
    out = set()
    for entry in entries:
        fid = entry.get("filament_id", "")
        if len(fid) == 5 and fid[2] == letter and fid[3:].isdigit():
            out.add(int(fid[3:]))
    return out


def next_id(catalog: Catalog, additions: Catalog, letter: str) -> str:
    """The template's letter group, Generic numbering (90+), first unused.

    Entries proposed earlier in the same run count as used, so two materials
    sharing a template letter never share an id.
    """
    used = used_numbers(catalog.values(), letter) | used_numbers(additions.values(), letter)
    number = max(used, default=89)
    while number < 99:
        number += 1
        if number not in used:
            return f"QF{letter}{number:02d}"
    raise SystemExit(f"no free ID in the {letter} group")


def spool_material(f: Entry) -> str:
    return (f.get("material") or "").strip().upper()


def spool_vendor(f: Entry) -> str:
    return ((f.get("vendor") or {}).get("name") or "Generic").strip()


def build_additions(
    catalog: Catalog,
    filaments: list[Entry],
    aliases: dict[str, str],
    vendor_policy: str,
    only: set[str] | None = None,
    vendor_variants: bool = False,
) -> tuple[Catalog, list[str]]:
    """New entries for fleet materials the catalog cannot express.

    With vendor_variants, a fleet (vendor, material) pair whose material the
    catalog knows but does not carry under that vendor also gets an entry,
    so the touchscreen can show e.g. "SUNLU PETG" beside Generic PETG.

    Returns (additions, skipped): additions keyed by display name, skipped
    listing materials with no sane template.
    """
    templates = {
        entry["type"].upper(): name
        for name, entry in catalog.items()
        if entry.get("filament_vendor") == "Generic"
    }
    representable = {e.get("type", "").upper() for e in catalog.values()}
    covered = {
        (e.get("type", "").upper(), (e.get("filament_vendor") or "").strip().lower())
        for e in catalog.values()
    }
    additions, skipped, seen, added = {}, [], set(), set()
    for f in filaments:
        material = spool_material(f)
        vendor = spool_vendor(f)
        if not material or (material, vendor) in seen:
            continue
        seen.add((material, vendor))
        if only is not None and material not in only:
            continue
        if material in added:
            continue
        if material in representable:
            variant = (
                vendor_variants
                and vendor != "Generic"
                and (material, vendor.lower()) not in covered
            )
            if not variant:
                continue  # representable; vendor already covered
        else:
            variant = False
            added.add(material)  # one entry per missing material
        template_name = templates.get(material)
        if template_name is None:
            neighbor = aliases.get(material)
            template_name = templates.get(neighbor) if neighbor else None
        if template_name is None:
            skipped.append(material)
            continue
        entry = copy.deepcopy(catalog[template_name])
        entry["type"] = material
        entry["filament_id"] = next_id(catalog, additions, catalog[template_name]["filament_id"][2])
        material_spools = [g for g in filaments if spool_material(g) == material]
        if variant:
            scoped = [g for g in material_spools if spool_vendor(g) == vendor]
            pool = scoped or material_spools
        else:
            pool = material_spools
        temps = [g["settings_extruder_temp"] for g in pool if g.get("settings_extruder_temp")]
        if temps:
            # Spoolman's field is an integer; key=float interprets it (or a
            # numeric string) numerically instead of lexically.
            center = int(max(temps, key=float))
            entry["nozzle_temperature"] = [center - 10, center + 10]
        if variant or (vendor_policy == "any" and vendor != "Generic"):
            vendor_label = re.sub(r"\s+", "-", vendor)
            name = f"{vendor_label} {material}"
            entry["filament_vendor"] = vendor
        else:
            name = "Generic " + material
        additions[name] = entry
    return additions, skipped


def serialize_catalog(entries: Catalog) -> str:
    """Stock serialization: indent-2, non-ASCII kept literal, trailing newline."""
    return json.dumps(entries, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=PRINTER, help="printer holding the live catalogs")
    parser.add_argument(
        "--catalog",
        default="",
        help="rehearse on a local catalog file instead of ssh "
        "(--apply then patches the local file and siblings)",
    )
    parser.add_argument("--spoolman", default=SPOOLMAN)
    parser.add_argument("--out", default="catalog-proposal.json")
    parser.add_argument(
        "--nozzle",
        action="append",
        default=[],
        help="nozzle width whose filament-<n>.json receives the "
        "entries; comma-separate or repeat (default 0.4)",
    )
    parser.add_argument(
        "--alias",
        action="append",
        default=[],
        help="extend the template map: MATERIAL=TEMPLATE (e.g. TPU=PETG)",
    )
    parser.add_argument(
        "--material",
        action="append",
        default=[],
        help="only consider these fleet materials; comma-separate or repeat",
    )
    parser.add_argument(
        "--vendor-policy",
        choices=("generic", "any"),
        default="generic",
        help="generic: always propose under Generic (known to render). "
        "any: propose under the fleet vendor, e.g. '3D Fuel PCTG'",
    )
    parser.add_argument(
        "--vendor-variants",
        action="store_true",
        help="also propose fleet vendor entries for materials the "
        "catalog already knows (e.g. 'SUNLU PETG' beside "
        "Generic PETG); pairs the catalog already carries "
        "are never re-proposed",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="install the additions (first-run backup beside each "
        "catalog file; additive-only enforced)",
    )
    parser.add_argument(
        "--rename",
        action="append",
        default=[],
        help="swap the key of an existing entry, OLD=NEW, keeping "
        "every field (e.g. a multi-word vendor's display "
        "label); previewed without --apply, performed with it",
    )
    args = parser.parse_args()

    if not args.catalog and not args.host:
        raise SystemExit(
            "no target: pass --host (a printer holding the live catalogs), "
            "or --catalog to run against local catalog files (rehearsal, "
            "or a real apply on the printer itself)"
        )

    nozzles = []
    for n in csv_args(args.nozzle, "0.4"):
        if not re.fullmatch(r"\d+\.\d+", n):
            raise SystemExit(f"--nozzle must look like 0.4, got {n!r}")
        nozzles.append(n)
    aliases = {**TEMPLATE_ALIASES, **parse_pairs(args.alias, "--alias")}
    wanted = csv_args(args.material, "")
    only = {m.upper() for m in wanted} or None
    read_host = "" if args.catalog else args.host

    paths = target_paths(nozzles, args.catalog)
    catalogs = {p: fetch_catalog(read_host, p) for p in paths}
    renames = parse_renames(args.rename)
    if renames:
        missing = [old for old, _ in renames if old not in catalogs[paths[0]]]
        if missing:
            raise SystemExit(f"rename source not in {paths[0]}: {missing!r}")
        catalogs = {p: apply_renames(e, renames) for p, e in catalogs.items()}
    primary = paths[0]
    filaments = fetch_filaments(args.spoolman)
    additions, skipped = build_additions(
        catalogs[primary],
        filaments,
        aliases,
        args.vendor_policy,
        only,
        vendor_variants=args.vendor_variants,
    )

    # Additive-only invariant, per file: every existing entry keeps its value.
    merged = {}
    for path, entries in catalogs.items():
        combined = dict(entries)
        combined.update(additions)
        assert all(entries[k] == combined[k] for k in entries), "existing entries changed: " + path
        merged[path] = combined

    if args.apply:
        for path in catalogs:
            write_catalog(read_host, path, serialize_catalog(merged[path]))
            verify = fetch_catalog(read_host, path)
            assert all(catalogs[path][k] == verify[k] for k in catalogs[path]), (
                "apply changed entries: " + path
            )
            assert all(verify[k] == merged[path][k] for k in additions), (
                "apply lost additions: " + path
            )
            print(f"applied {path}")
        print("next: restart klippy when idle; the touchscreen list follows klippy state")

    proposal = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "additive_check": (
            f"passed: {len(catalogs[primary])} existing entries unchanged, +{len(additions)} new"
        ),
        "targets": paths,
        "renames": [{"from": old, "to": new} for old, new in renames],
        "skipped_no_sane_neighbor": skipped,
        "additions": additions,
        "note": "proposal only. Applying is manual: review, then --apply, "
        "then restart klippy when idle.",
    }
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(proposal, handle, indent=1)
    print(
        json.dumps(
            {
                "existing": len(catalogs[primary]),
                "additions": sorted(additions),
                "skipped": skipped,
                "renames": [f"{old} -> {new}" for old, new in renames],
                "targets": paths,
                "wrote": args.out,
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
