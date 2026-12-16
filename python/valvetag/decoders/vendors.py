"""The TigerTag tag format (NTAG21x, an open standard with an offline ID
database).

The decoder and the bundled ID database are adapted from OpenRFID
(https://github.com/suchmememanyskill/OpenRFID, GPL-3.0),
which builds on the TigerTag project. Ported to Python 3.8."""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import struct
from typing import Any

from ..tag import KIND_TYPE2, Filament, Tag
from .ndef import NdefRecord

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

# --- TigerTag --------------------------------------------------------------

TIGERTAG_IDS = (0x5BF59264, 0xBC0FCB97)
TIGERTAG_EPOCH = 946684800  # 2000-01-01
_TIGERTAG_DB: dict[str, dict[int, dict[str, Any]]] | None = None


def _tigertag_db() -> dict[str, dict[int, dict[str, Any]]]:
    """Offline copies of TigerTag's ID tables, loaded on first use."""
    global _TIGERTAG_DB
    if _TIGERTAG_DB is not None:
        return _TIGERTAG_DB
    db: dict[str, dict[int, dict[str, Any]]] = {}
    for name in ("material", "brand", "aspect", "diameter"):
        path = os.path.join(DATA_DIR, "tigertag", f"id_{name}.json")
        try:
            with open(path, encoding="utf-8") as handle:
                db[name] = {int(e["id"]): e for e in json.load(handle) if "id" in e}
        except (OSError, ValueError, KeyError):
            db[name] = {}
    _TIGERTAG_DB = db
    return db


def decode_tigertag(
    tag: Tag, records: list[NdefRecord], settings: dict[str, Any]
) -> Filament | None:
    if tag.kind != KIND_TYPE2 or len(tag.memory) < 16 + 36:
        return None
    u = tag.memory[16:]
    if struct.unpack_from(">I", u, 0)[0] not in TIGERTAG_IDS:
        return None
    db = _tigertag_db()
    material_id = struct.unpack_from(">H", u, 8)[0]
    entry = db["material"].get(material_id, {})
    material = entry.get("material_type") or entry.get("label") or "PLA"
    if entry.get("filled_type"):
        material = f"{material}-{entry['filled_type']}"
    modifiers = []
    for aspect_id in (u[10], u[11]):
        label = db["aspect"].get(aspect_id, {}).get("label")
        if label and label not in ("None", "-"):
            modifiers.append(label)
    brand = db["brand"].get(struct.unpack_from(">H", u, 14)[0], {}).get("name")
    diameter = db["diameter"].get(u[13], {}).get("label")
    measure = (u[20] << 16) | (u[21] << 8) | u[22]
    unit = u[23]
    weight = measure * 1000 if unit in (2, 35) else measure / 1000.0 if unit == 10 else measure
    recommended = entry.get("recommended") or {}
    stamp = struct.unpack_from(">I", u, 32)[0]
    manufactured: str | None = None
    if stamp:
        with contextlib.suppress(ValueError, OverflowError, OSError):
            manufactured = (
                datetime.datetime.fromtimestamp(stamp + TIGERTAG_EPOCH, datetime.timezone.utc)
                .date()
                .isoformat()
            )
    return Filament(
        "TigerTag",
        material=material,
        modifiers=modifiers,
        brand=brand,
        color=u[16:19].hex(),
        alpha=u[19],
        diameter=float(diameter) if diameter else 1.75,
        weight=int(weight) if weight else None,
        nozzle_min=struct.unpack_from(">H", u, 24)[0] or None,
        nozzle_max=struct.unpack_from(">H", u, 26)[0] or None,
        bed_temp=u[31] or u[30] or recommended.get("bedTempMax"),
        dry_temp=u[28] or None,
        dry_time=u[29] or None,
        external_id=f"tigertag:{struct.unpack_from('>I', u, 4)[0]}",
        manufactured=manufactured,
    )
