# The tests assert decode()'s successful shape: a None here is the test's
# failure path, not a value these assertions handle.
# pyright: reportOptionalMemberAccess=false

import glob
import json
import os
import struct
import unittest

from helpers import long_mime_record, mime_record, text_record, tlv, type2_tag, uri_record
from valvetag import decoders
from valvetag.decoders import cbor, ndef
from valvetag.tag import Tag

HERE = os.path.dirname(os.path.abspath(__file__))


class CborTest(unittest.TestCase):
    def test_types(self):
        self.assertEqual(cbor.decode(bytes.fromhex("1903e8"))[0], 1000)
        self.assertEqual(cbor.decode(bytes.fromhex("20"))[0], -1)
        self.assertEqual(cbor.decode(bytes.fromhex("f93e00"))[0], 1.5)
        self.assertEqual(cbor.decode(bytes.fromhex("6449455446"))[0], "IETF")
        self.assertEqual(
            cbor.decode(bytes.fromhex("bf61610161629f0203ffff"))[0], {"a": 1, "b": [2, 3]}
        )
        value, end = cbor.decode(bytes.fromhex("a201020304ff"))
        self.assertEqual((value, end), ({1: 2, 3: 4}, 5))


class NdefTest(unittest.TestCase):
    def test_null_tlvs_and_records(self):
        message = text_record("hi", last=False) + uri_record(4, "example.com", first=False)
        tag = type2_tag()
        memory = bytearray(tag.memory)
        data = b"\x00\x00" + b"\x01\x03\xa0\x0c\x34" + tlv(message)
        memory[16 : 16 + len(data)] = data
        tag.memory = bytes(memory)
        records = ndef.tag_records(tag)
        self.assertEqual([r.text() for r in records[:1]], ["hi"])
        self.assertEqual(records[1].uri(), "https://example.com")

    def test_long_tlv(self):
        message = long_mime_record("application/x-test", b"x" * 400)
        tag = type2_tag(message, pages=231)
        records = ndef.tag_records(tag)
        self.assertEqual(len(records[0].payload), 400)

    def test_type5_8_byte_cc(self):
        message = text_record("PLA:FF0000")
        memory = bytes([0xE2, 0x40, 0x00, 0x01, 0x00, 0x00, 0x04, 0x00]) + tlv(message)
        tag = Tag(b"\xe0" * 8, "iso15693", "type5", memory.ljust(64, b"\x00"))
        filament, _ = decoders.decode(tag)
        self.assertEqual((filament.material, filament.color), ("PLA", "FF0000"))

    def test_mifare_classic_mad(self):
        memory = bytearray(1024)
        mad = bytearray(32)
        mad[2:4] = (0x03E1).to_bytes(2, "little")  # sector 1 = NDEF
        mad[4:6] = (0x03E1).to_bytes(2, "little")  # sector 2 = NDEF
        memory[16:48] = mad
        area = tlv(text_record("SPOOL:7"))
        memory[64 : 64 + len(area)] = area
        tag = Tag(b"\x01\x02\x03\x04", "iso14443a", "mifare_classic", bytes(memory), sak=0x08)
        tag.sectors_read = {0, 1, 2}
        filament, _ = decoders.decode(tag)
        self.assertEqual(filament.spool_id, 7)


class OpenFormatTest(unittest.TestCase):
    def test_openprinttag_vectors(self):
        expected = {
            "01_data.bin": ("PLA", "Prusament", "3D3E3D", 1012, 205, 225),
            "02_data.bin": ("PETG", "Prusament", "24292A", 1050, 240, 260),
            "sample_tag.bin": ("PLA", "Prusament", "3D3E3D", 1012, 205, 220),
        }
        for name, (material, brand, color, weight, nmin, nmax) in expected.items():
            with open(os.path.join(HERE, "vectors", "openprinttag", name), "rb") as handle:
                tag = Tag(b"\xe0\x04" + b"\x00" * 6, "iso15693", "type5", handle.read())
            filament, _ = decoders.decode(tag)
            self.assertEqual(filament.fmt, "OpenPrintTag", name)
            self.assertEqual(
                (
                    filament.material,
                    filament.brand,
                    filament.color,
                    filament.weight,
                    filament.nozzle_min,
                    filament.nozzle_max,
                ),
                (material, brand, color, weight, nmin, nmax),
                name,
            )

    def test_openprinttag_consumed_weight(self):
        with open(os.path.join(HERE, "vectors", "openprinttag", "03_data.bin"), "rb") as handle:
            tag = Tag(b"\xe0" * 8, "iso15693", "type5", handle.read())
        self.assertEqual(decoders.decode(tag)[0].weight, 1050 - 444)

    def test_all_vectors_parse(self):
        for path in glob.glob(os.path.join(HERE, "vectors", "openprinttag", "*.bin")):
            with open(path, "rb") as handle:
                tag = Tag(b"\xe0" * 8, "iso15693", "type5", handle.read())
            self.assertEqual(decoders.decode(tag)[0].fmt, "OpenPrintTag")

    def test_openspool(self):
        payload = json.dumps(
            {
                "protocol": "openspool",
                "version": "1.0",
                "type": "PETG",
                "subtype": "Rapid",
                "color_hex": "#AFAFAF",
                "additional_color_hexes": ["EEFFEE"],
                "alpha": "80",
                "brand": "Elegoo",
                "min_temp": "230",
                "max_temp": "260",
                "weight": 1000,
            }
        ).encode()
        filament, _ = decoders.decode(type2_tag(mime_record("application/json", payload)))
        self.assertEqual(filament.fmt, "OpenSpool")
        self.assertEqual(
            (
                filament.material,
                filament.modifiers,
                filament.color,
                filament.alpha,
                filament.extra_colors,
                filament.nozzle_temp,
            ),
            ("PETG", ["Rapid"], "AFAFAF", 0x80, ["EEFFEE"], 245),
        )

    def test_opentag3d_v2(self):
        payload = bytearray(0xD8)
        payload[0:2] = (2001).to_bytes(2, "big")
        payload[0x02:0x05] = b"PLA"
        payload[0x07:0x0B] = b"Silk"
        payload[0x0C:0x14] = b"Polymake"
        payload[0x3C:0x40] = b"\x11\x22\x33\xff"
        payload[0x8C:0x8E] = (1750).to_bytes(2, "big")
        payload[0x90] = 42  # 210 C
        payload[0x9E:0xA0] = (1000).to_bytes(2, "big")
        filament, _ = decoders.decode(
            type2_tag(mime_record("application/opentag3d", bytes(payload)))
        )
        self.assertEqual(
            (
                filament.fmt,
                filament.material,
                filament.modifiers,
                filament.brand,
                filament.color,
                filament.nozzle_max,
                filament.weight,
                filament.diameter,
            ),
            ("OpenTag3D", "PLA", ["Silk"], "Polymake", "112233", 210, 1000, 1.75),
        )

    def test_spoolman_references(self):
        filament, _ = decoders.decode(type2_tag(text_record("SPOOL:23\nFILAMENT:14\n")))
        self.assertEqual(
            (filament.fmt, filament.spool_id, filament.filament_id), ("Spoolman", 23, 14)
        )
        filament, _ = decoders.decode(type2_tag(uri_record(0, "web+spoolman:s-5")))
        self.assertEqual(filament.spool_id, 5)
        filament, _ = decoders.decode(type2_tag(uri_record(3, "spoolman.local:7912/spool/show/9")))
        self.assertEqual(filament.spool_id, 9)

    def test_reference_merges_into_richer_format(self):
        payload = json.dumps(
            {"protocol": "openspool", "type": "PLA", "color_hex": "FF0000"}
        ).encode()
        message = mime_record("application/json", payload, last=False) + text_record(
            "SPOOL:3", first=False
        )
        filament, _ = decoders.decode(type2_tag(message))
        self.assertEqual((filament.fmt, filament.spool_id), ("OpenSpool", 3))

    def test_text(self):
        for text, expected in (
            ("PLA:FF0000", ("PLA", "FF0000")),
            ("PETG #00ff00", ("PETG", "00FF00")),
            ("PLA Silk;123456;Sunlu", ("PLA", "123456")),
        ):
            filament, _ = decoders.decode(type2_tag(text_record(text)))
            self.assertEqual((filament.material, filament.color), expected, text)
        filament, _ = decoders.decode(type2_tag(text_record("PLA Silk;123456;Sunlu")))
        self.assertEqual((filament.modifiers, filament.brand), (["Silk"], "Sunlu"))

    def test_spoolease(self):
        filament, _ = decoders.decode(
            type2_tag(
                uri_record(
                    4,
                    "tag.spoolease.io/S1?M=PLA-S&MS=Matte&B=Bambu&CC=112233FF;445566FF&NN=190&NX=230",
                )
            )
        )
        self.assertEqual(
            (
                filament.fmt,
                filament.material,
                filament.color,
                filament.extra_colors,
                filament.nozzle_min,
            ),
            ("SpoolEase", "PLA", "112233", ["445566"], 190),
        )

    def test_unknown_tag(self):
        filament, records = decoders.decode(type2_tag(b"\x00" * 10))
        self.assertIsNone(filament)


class TigerTagTest(unittest.TestCase):
    def test_tigertag(self):
        user = bytearray(96)
        struct.pack_into(">I", user, 0, 0xBC0FCB97)
        struct.pack_into(">I", user, 4, 1234)
        struct.pack_into(">H", user, 8, 9691)  # EVA in the bundled table
        user[13] = 56  # 1.75 mm
        user[16:20] = b"\x10\x20\x30\xff"
        user[20:23] = (1000).to_bytes(3, "big")
        user[23] = 21  # grams
        struct.pack_into(">H", user, 24, 200)
        struct.pack_into(">H", user, 26, 220)
        filament, _ = decoders.decode(type2_tag(user=bytes(user)))
        self.assertEqual(
            (
                filament.fmt,
                filament.material,
                filament.color,
                filament.weight,
                filament.diameter,
                filament.nozzle_min,
            ),
            ("TigerTag", "EVA", "102030", 1000, 1.75, 200),
        )

    def test_keysets(self):
        self.assertEqual(decoders.mifare_keysets(b"\x01\x02\x03\x04", {}), [])
        keysets = decoders.mifare_keysets(
            b"\x01\x02\x03\x04", {"extra_mifare_keys": [b"\x44" * 6, b"\x55" * 6]}
        )
        self.assertEqual([k.name for k in keysets], ["custom", "custom2"])
        self.assertEqual(keysets[0].keys_a[0], b"\x44" * 6)
        self.assertEqual(keysets[1].keys_b[15], b"\x55" * 6)


if __name__ == "__main__":
    unittest.main()
