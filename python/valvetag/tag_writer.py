"""Writing a spool to a tag: OpenSpool (NTAG, ISO 15693) or OpenPrintTag
(ISO 15693), the same images LaneTag's Station Wi-Fi writes (tag_image.cpp
on its feat/tag-write branch), so a tag written by either reads the same.

SpoolData describes the spool; plan() turns it into the bytes for one tag
and write_tag() puts them on the card a reader has selected."""

from __future__ import annotations

import struct
from collections.abc import Sequence
from typing import Any

from .readers.base import CardSession
from .tag import KIND_MIFARE_CLASSIC, KIND_TYPE2, KIND_TYPE4, KIND_TYPE5, Tag, normalize_color

OPENSPOOL_MIME = b"application/json"
OPENPRINTTAG_MIME = b"application/vnd.openprinttag"

FORMAT_AUTO = "auto"
FORMAT_OPENSPOOL = "openspool"
FORMAT_OPENPRINTTAG = "openprinttag"
FORMATS = (FORMAT_AUTO, FORMAT_OPENSPOOL, FORMAT_OPENPRINTTAG)

# Formats a tag may hold and still be overwritten.
OVERWRITABLE = ("OpenSpool", "OpenPrintTag", "Spoolman")

MAX_CC4_MEMORY = 2040  # an ISO 15693 CC of 4 bytes counts memory in 8 byte units


class WriteRefused(Exception):
    """This tag cannot take the spool; another tag may."""


class WriteFailed(Exception):
    """Writing started and did not finish."""


class SpoolData:
    """A spool as Spoolman describes it (LaneTag's SpoolData)."""

    def __init__(
        self,
        spool_id: int = 0,
        material: str = "",
        brand: str = "",
        name: str = "",
        color: str | None = None,
        alpha: int | None = None,
        diameter: float = 0.0,
        density: float = 0.0,
        weight: int | float = 0,
        used_weight: int | float = 0,
        spool_weight: int | float = 0,
        nozzle_temp: int = 0,
        bed_temp: int = 0,
    ) -> None:
        self.spool_id = int(spool_id or 0)
        self.material = material or ""
        self.brand = brand or ""
        self.name = name or ""
        self.color = normalize_color(color) if color else None  # "RRGGBB"
        self.alpha = alpha  # 0-255 or None
        self.diameter = float(diameter or 0)
        self.density = float(density or 0)
        self.weight = int(weight or 0)
        self.used_weight = int(used_weight or 0)
        self.spool_weight = int(spool_weight or 0)
        self.nozzle_temp = int(nozzle_temp or 0)
        self.bed_temp = int(bed_temp or 0)

    @classmethod
    def from_spoolman(cls, spool: dict[str, Any]) -> SpoolData:
        """From a Spoolman spool object (GET /api/v1/spool/<id>)."""
        filament = spool.get("filament") or {}
        vendor = filament.get("vendor") or {}
        raw = str(filament.get("color_hex") or "").lstrip("#")
        color = raw[:6] if len(raw) >= 6 else None
        if not color:
            multi = str(filament.get("multi_color_hexes") or "").split(",")
            color = next(
                (c.strip().lstrip("#")[:6] for c in multi if len(c.strip().lstrip("#")) >= 6),
                None,
            )
        alpha = None
        if len(raw) == 8:
            try:
                alpha = int(raw[6:8], 16)
            except ValueError:
                alpha = None
        return cls(
            spool_id=spool.get("id") or 0,
            material=filament.get("material") or "",
            brand=vendor.get("name") or "",
            name=filament.get("name") or "",
            color=color,
            alpha=alpha,
            diameter=filament.get("diameter") or 0,
            density=filament.get("density") or 0,
            weight=spool.get("initial_weight") or filament.get("weight") or 0,
            used_weight=spool.get("used_weight") or 0,
            spool_weight=spool.get("spool_weight") or filament.get("spool_weight") or 0,
            nozzle_temp=filament.get("settings_extruder_temp") or 0,
            bed_temp=filament.get("settings_bed_temp") or 0,
        )

    def title(self) -> str:
        words = [w for w in (self.brand, self.material, self.name) if w]
        text = " ".join(words) or "Filament"
        return f"#{self.spool_id} {text}" if self.spool_id else text


# NDEF -----------------------------------------------------------------------


def record_header(type_len: int, payload_len: int) -> int:
    return 2 + (1 if payload_len < 256 else 4) + type_len


def tlv_size(message_len: int) -> int:
    return (2 if message_len < 0xFF else 4) + message_len


def ndef_mime_message(mime: bytes, payload: bytes) -> bytes:
    payload = bytes(payload)
    short = len(payload) < 256
    out = bytearray([0xC0 | (0x10 if short else 0x00) | 0x02, len(mime)])
    out += bytes([len(payload)]) if short else struct.pack(">I", len(payload))
    out += mime + payload
    return bytes(out)


def tlv_area(message: bytes, capacity: int) -> bytes:
    out = bytearray([0x03])
    if len(message) < 0xFF:
        out.append(len(message))
    else:
        out += bytes([0xFF, len(message) >> 8, len(message) & 0xFF])
    out += message
    if len(out) < capacity:
        out.append(0xFE)
    return bytes(out)


# OpenSpool --------------------------------------------------------------------


def _json_string(text: str) -> str:
    out = ['"']
    for ch in text:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) < 0x20:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _number(value: float) -> str:
    text = f"{value:.2f}"
    text = text.rstrip("0")
    return text.rstrip(".")


def _openspool_fitting(
    spool: SpoolData, capacity: int, numeric_temps: bool
) -> tuple[bytes | None, list[str]]:
    temp = (lambda t: str(t)) if numeric_temps else (lambda t: _json_string(str(t)))
    material = (spool.material or "PLA").upper()
    fields = [
        ("protocol", _json_string("openspool"), False),
        ("version", _json_string("1.0"), False),
        ("type", _json_string(material), False),
        ("color_hex", _json_string(spool.color or "FFFFFF"), False),
        ("brand", _json_string(spool.brand or "Generic"), False),
    ]
    if spool.nozzle_temp > 0:
        fields += [
            ("min_temp", temp(spool.nozzle_temp), False),
            ("max_temp", temp(spool.nozzle_temp), False),
        ]
    # Optional, the most useful first; dropped from the end. The spool ID
    # goes last: an NTAG213 often has no room for it next to the rest.
    if spool.spool_id > 0:
        fields.append(("spool_id", str(spool.spool_id), True))
    if spool.bed_temp > 0:
        fields += [
            ("bed_max_temp", temp(spool.bed_temp), True),
            ("bed_min_temp", temp(spool.bed_temp), True),
        ]
    if spool.alpha is not None and 0 <= spool.alpha < 255:
        fields.append(("alpha", _json_string(f"{spool.alpha:02X}"), True))
    if spool.diameter > 0:
        fields.append(("diameter", _number(spool.diameter), True))
    if spool.weight > 0:
        fields.append(("weight", str(spool.weight), True))
    skipped = []
    while True:
        text = "{" + ",".join(f'"{k}":{v}' for k, v, _ in fields) + "}"
        data = text.encode("utf-8")
        message = record_header(len(OPENSPOOL_MIME), len(data)) + len(data)
        if not capacity or tlv_size(message) <= capacity:
            return data, skipped
        if not fields or not fields[-1][2]:
            return None, skipped
        skipped.insert(0, fields[-1][0])
        fields.pop()


def openspool_json(spool: SpoolData, capacity: int) -> tuple[bytes | None, list[str]]:
    """(JSON bytes, names of the fields left out), or (None, ...) when even
    the required fields do not fit capacity bytes of TLV area."""
    data, skipped = _openspool_fitting(spool, capacity, False)
    if data is None or "spool_id" in skipped:
        numeric, numeric_skipped = _openspool_fitting(spool, capacity, True)
        if numeric is not None and (
            data is None or len(", ".join(numeric_skipped)) < len(", ".join(skipped))
        ):
            data, skipped = numeric, numeric_skipped
    return data, skipped


# OpenPrintTag (CBOR) -----------------------------------------------------------

MATERIAL_TYPES = (
    "PLA",
    "PETG",
    "TPU",
    "ABS",
    "ASA",
    "PC",
    "PCTG",
    "PP",
    "PA6",
    "PA11",
    "PA12",
    "PA66",
    "CPE",
    "TPE",
    "HIPS",
    "PHA",
    "PET",
    "PEI",
    "PBT",
    "PVB",
    "PVA",
    "PEKK",
    "PEEK",
    "BVOH",
    "TPC",
    "PPS",
    "PPSU",
    "PVC",
    "PEBA",
    "PVDF",
    "PPA",
    "PCL",
    "PES",
    "PMMA",
    "POM",
    "PPE",
    "PS",
    "PSU",
    "TPI",
    "SBS",
    "OBC",
    "EVA",
    "PA612",
)
AUX_SIZE = 32
AUX_SPOOL_ID = 65400


def _cbor_head(major: int, value: int) -> bytes:
    major <<= 5
    if value < 24:
        return bytes([major | value])
    if value <= 0xFF:
        return bytes([major | 24, value])
    if value <= 0xFFFF:
        return bytes([major | 25]) + struct.pack(">H", value)
    if value <= 0xFFFFFFFF:
        return bytes([major | 26]) + struct.pack(">I", value)
    return bytes([major | 27]) + struct.pack(">Q", value)


def _cbor(value: int | float | bytes | str) -> bytes:
    if isinstance(value, float):
        return b"\xfa" + struct.pack(">f", value)
    if isinstance(value, int):
        return _cbor_head(0, value)
    if isinstance(value, (bytes, bytearray)):
        return _cbor_head(2, len(value)) + bytes(value)
    data = str(value).encode("utf-8")
    return _cbor_head(3, len(data)) + data


def _cbor_map(pairs: Sequence[tuple[int, int | float | bytes | str]]) -> bytes:
    out = bytearray(_cbor_head(5, len(pairs)))
    for key, value in pairs:
        out += _cbor(key) + _cbor(value)
    return bytes(out)


def _clip(text: str, limit: int) -> str:
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[:limit].decode("utf-8", "ignore")


def _main_section(spool: SpoolData) -> bytes:
    material = spool.material.upper()
    abbreviation = ""
    if material in MATERIAL_TYPES:
        mtype = MATERIAL_TYPES.index(material)
    else:
        # "PLA+", "PETG-CF": the base material as the type, the whole name
        # as the abbreviation.
        end = 0
        while end < len(material) and material[end].isalnum():
            end += 1
        base = material[:end]
        mtype = MATERIAL_TYPES.index(base) if base in MATERIAL_TYPES else -1
        if material:
            abbreviation = _clip(material, 7)
    pairs: list[tuple[int, int | float | bytes | str]] = [(8, 0)]  # FFF
    if mtype >= 0:
        pairs.append((9, mtype))
    if abbreviation:
        pairs.append((52, abbreviation))
    if spool.name:
        pairs.append((10, _clip(spool.name, 63)))
    if spool.brand:
        pairs.append((11, _clip(spool.brand, 31)))
    if spool.weight > 0:
        pairs.append((16, spool.weight))
    if spool.spool_weight > 0:
        pairs.append((18, spool.spool_weight))
    if spool.color:
        rgb = bytes.fromhex(spool.color)
        if spool.alpha is not None and 0 <= spool.alpha < 255:
            rgb += bytes([spool.alpha])
        pairs.append((19, rgb))
    if spool.density > 0:
        pairs.append((29, float(spool.density)))
    if spool.diameter > 0:
        pairs.append((30, float(spool.diameter)))
    if spool.nozzle_temp > 0:
        pairs += [(34, spool.nozzle_temp), (35, spool.nozzle_temp)]
    if spool.bed_temp > 0:
        pairs += [(37, spool.bed_temp), (38, spool.bed_temp)]
    return _cbor_map(pairs)


def _aux_section(spool: SpoolData) -> bytes:
    pairs: list[tuple[int, int | float | bytes | str]] = []
    if spool.used_weight > 0:
        pairs.append((0, spool.used_weight))
    if spool.spool_id > 0:
        pairs += [(2, "spoolman"), (AUX_SPOOL_ID, spool.spool_id)]
    return _cbor_map(pairs)


def openprinttag_payload(
    spool: SpoolData, capacity: int, area_start: int, block_size: int
) -> bytes | None:
    """The record payload (meta, main, aux), filling the TLV area as the
    spec recommends, with aux on a block boundary; None when it does not fit."""
    mime_len = len(OPENPRINTTAG_MIME)
    payload_len = 0
    for length in range(capacity, 0, -1):
        if tlv_size(record_header(mime_len, length) + length) <= capacity:
            payload_len = length
            break
    main, aux = _main_section(spool), _aux_section(spool)
    aux_size = max(len(aux), AUX_SIZE)
    if payload_len < aux_size:
        return None
    message = record_header(mime_len, payload_len) + payload_len
    payload_start = area_start + (2 if message < 0xFF else 4) + record_header(mime_len, payload_len)
    aux_at = payload_len - aux_size
    if block_size > 1:
        aux_at -= (payload_start + aux_at) % block_size
    meta = _cbor_map([(2, aux_at)])
    if len(meta) + len(main) > aux_at:
        return None
    payload = bytearray(payload_len)
    payload[: len(meta)] = meta
    payload[len(meta) : len(meta) + len(main)] = main
    payload[aux_at : aux_at + len(aux)] = aux
    return bytes(payload)


# Tags ----------------------------------------------------------------------------


def refusal(tag: Tag, decoded_format: str | None) -> str | None:
    """Why this tag must not be overwritten, or None. decoded_format is the
    format a decoder found on it (None for blank or unknown data)."""
    if tag.kind == KIND_MIFARE_CLASSIC:
        return (
            "This is a MIFARE Classic tag (Bambu Lab, Creality and Snapmaker spools use"
            " these); it is not written"
        )
    if tag.kind == KIND_TYPE4:
        return "This is an ISO-DEP (Type 4) tag; it is not written"
    if tag.kind not in (KIND_TYPE2, KIND_TYPE5):
        return "This kind of tag cannot be written"
    if decoded_format and decoded_format not in OVERWRITABLE:
        return (
            f"This tag holds {decoded_format} data; only blank, OpenSpool, OpenPrintTag and"
            " Spoolman tags are overwritten"
        )
    return None


class Plan:
    """What to write: data from unit `first` on (a unit is a page or a block
    of unit_size bytes), and what it is."""

    def __init__(self, first: int, data: bytes, unit_size: int, written: str, note: str) -> None:
        self.first = first
        self.data = data
        self.unit_size = unit_size
        self.written = written  # "OpenSpool" / "OpenPrintTag"
        self.note = note  # fields left out, or ""


def plan(tag: Tag, spool: SpoolData, fmt: str = FORMAT_AUTO) -> Plan:
    """A Plan for this tag, or raise WriteRefused."""
    if tag.kind == KIND_TYPE2:
        return _plan_type2(tag, spool, fmt)
    if tag.kind == KIND_TYPE5:
        return _plan_type5(tag, spool, fmt)
    raise WriteRefused("This kind of tag cannot be written")


def _plan_type2(tag: Tag, spool: SpoolData, fmt: str) -> Plan:
    m = tag.memory
    if len(m) < 16 or m[12] != 0xE1:
        raise WriteRefused(
            "This tag is not NDEF formatted (its capability container, page 3, starts"
            f" {m[12] if len(m) > 12 else 0:02X}); format it with a phone app such as NFC Tools"
            " first"
        )
    if m[15] & 0x0F:
        raise WriteRefused(f"This tag is read-only (capability container access byte {m[15]:02X})")
    if m[10] or m[11]:
        raise WriteRefused(f"This tag has lock bits set (lock bytes {m[10]:02X} {m[11]:02X})")
    if fmt == FORMAT_OPENPRINTTAG:
        raise WriteRefused(
            "OpenPrintTag is for ISO 15693 tags (ICODE SLIX2); this is an NTAG. Use OpenSpool"
            " for it"
        )
    capacity = m[14] * 8
    data, skipped = openspool_json(spool, capacity)
    if data is None:
        raise WriteRefused(
            f"{spool.title()} does not fit this tag's {capacity} bytes, even without the"
            " optional fields; use an NTAG215 or NTAG216"
        )
    area = tlv_area(ndef_mime_message(OPENSPOOL_MIME, data), capacity)
    return Plan(4, area, 4, "OpenSpool", ", ".join(skipped))


def _type5_cc(memory):
    return bytes([0xE1, 0x40, memory // 8, 0x01])


def _plan_type5(tag: Tag, spool: SpoolData, fmt: str) -> Plan:
    m = tag.memory
    block = tag.block_size or 4
    if len(m) < 8 or block not in (4, 8):
        raise WriteRefused(
            f"This ISO 15693 tag's memory could not be read ({len(m)} bytes, block size {block})"
        )
    has_cc = m[0] in (0xE1, 0xE2)
    if has_cc:
        if m[1] & 0x03:
            raise WriteRefused(
                f"This tag is read-only (capability container {m[0]:02X} {m[1]:02X})"
            )
        cc_len = 4 if m[2] else 8
        memory = m[2] * 8 if m[2] else ((m[6] << 8) | m[7]) * 8
        memory = min(memory, len(m))
        image = bytearray(m[:cc_len])
    else:
        memory = min(len(m), MAX_CC4_MEMORY)
        cc_len = 4
        image = bytearray(_type5_cc(memory))
    if memory <= cc_len + 16:
        raise WriteRefused(f"This tag is too small ({memory} bytes)")
    capacity = memory - cc_len
    skipped = []
    if fmt != FORMAT_OPENSPOOL:
        payload = openprinttag_payload(spool, capacity, cc_len, block)
        if payload is None:
            raise WriteRefused(
                f"{spool.title()} does not fit this tag's {capacity} bytes as OpenPrintTag"
            )
        message = ndef_mime_message(OPENPRINTTAG_MIME, payload)
        written = "OpenPrintTag"
    else:
        data, skipped = openspool_json(spool, capacity)
        if data is None:
            raise WriteRefused(f"{spool.title()} does not fit this tag's {capacity} bytes")
        message = ndef_mime_message(OPENSPOOL_MIME, data)
        written = "OpenSpool"
    area = tlv_area(message, capacity)
    first = 0
    if has_cc and cc_len % block == 0:
        # A capability container already there stays (its block may be locked).
        first = cc_len // block
        image = bytearray()
    image += area
    return Plan(first, bytes(image), block, written, ", ".join(skipped))


def write_tag(session: CardSession, tag: Tag, p: Plan) -> int:
    """Write a Plan to the selected card; raise WriteFailed. The first unit
    (the NDEF TLV's start) goes last, so a tag pulled away half way keeps
    reading as empty rather than as a cut-off message."""
    data = bytes(p.data)
    pad = (-len(data)) % p.unit_size
    data += b"\x00" * pad
    units = [data[i : i + p.unit_size] for i in range(0, len(data), p.unit_size)]
    order = list(range(1, len(units))) + [0]
    write = session.type2_write if tag.kind == KIND_TYPE2 else session.iso15693_write
    for index in order:
        ok = None
        for _attempt in range(3):
            ok = write(p.first + index, units[index])
            if ok:
                break
            if ok is None:
                raise WriteFailed("this reader cannot write tags")
            if tag.kind == KIND_TYPE2 and not session.reselect():
                raise WriteFailed("the tag left the reader")
        if not ok:
            raise WriteFailed(f"the tag did not accept unit {p.first + index}")
    return len(data)
