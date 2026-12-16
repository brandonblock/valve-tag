"""The `lane_tags valvetag` object (lane-status-spec section 2.4)."""

from __future__ import annotations

import unittest
from typing import Any

import test_plugin as plugin_tests
from helpers import text_record, type2_tag
from test_plugin import afc_lanes
from valvetag import __version__, lane_tags
from valvetag.klipper_plugin import ValvetagKlipper
from valvetag.readers.base import Reader
from valvetag.readers.ccid import CcidReader
from valvetag.readers.pn532 import Pn532Reader
from valvetag.readers.rc522 import Rc522Reader

KEYS = {"spec_version", "version", "tags", "assign", "cancel"}


def status(plugin: ValvetagKlipper) -> dict[str, Any]:
    return plugin.printer.lookup_object("lane_tags valvetag").get_status(0.0)


class LaneTagsTest(unittest.TestCase):
    def test_registered_with_every_key_from_the_start(self):
        plugin, _, _ = plugin_tests.make_plugin()
        st = status(plugin)
        self.assertEqual(set(st), KEYS)
        self.assertEqual(st["spec_version"], "0.1")
        self.assertEqual(st["version"], __version__)
        self.assertEqual((st["assign"], st["cancel"]), ("NFC_ASSIGN", "NFC_CANCEL"))
        self.assertEqual(
            st["tags"],
            {
                "readers": {"valvetag": {"type": None, "alive": False, "lanes": [], "port": None}},
                "lanes": {},
                "pending": None,
            },
        )

    def test_reader_connected_and_lost(self):
        plugin, _, _ = plugin_tests.make_plugin()
        reader = Pn532Reader("/dev/ttyUSB0")
        plugin._reader_changed(
            "connected", "PN532 on /dev/ttyUSB0", "", lane_tags.reader_details(reader)
        )
        self.assertEqual(
            status(plugin)["tags"]["readers"]["valvetag"],
            {"type": "pn532", "alive": True, "lanes": [], "port": "/dev/ttyUSB0"},
        )
        plugin._reader_changed("searching", "", "gone")
        # Still the same reader, just not answering.
        self.assertEqual(
            status(plugin)["tags"]["readers"]["valvetag"],
            {"type": "pn532", "alive": False, "lanes": [], "port": "/dev/ttyUSB0"},
        )

    def test_new_dicts_each_status(self):
        plugin, _, _ = plugin_tests.make_plugin()
        self.assertIsNot(status(plugin)["tags"], status(plugin)["tags"])

    def test_pending_tag_and_spool(self):
        plugin, gcode, objects = plugin_tests.make_plugin()
        objects["AFC"] = afc_lanes()
        scan = plugin._process(type2_tag(text_record("PETG:00FF00")))
        scan.spool = {"id": 12, "extra": {}, "filament": {"material": "PETG"}}
        plugin._handle_scan(scan)
        self.assertEqual(
            status(plugin)["tags"]["pending"],
            {"uid": scan.uid, "spool": {"tracker": "spoolman", "id": "12"}},
        )
        gcode.commands["NFC_CANCEL"](plugin_tests.FakeGcmd(gcode))
        self.assertIsNone(status(plugin)["tags"]["pending"])

    def test_pending_without_a_spool(self):
        plugin, _, objects = plugin_tests.make_plugin()
        objects["AFC"] = afc_lanes()
        scan = plugin._process(type2_tag(text_record("PETG:00FF00")))
        plugin._handle_scan(scan)
        self.assertEqual(status(plugin)["tags"]["pending"], {"uid": scan.uid, "spool": None})

    def test_reader_types_and_ports(self):
        self.assertEqual(
            lane_tags.reader_details(Pn532Reader("/dev/ttyACM0")),
            {"type": "pn532", "port": "/dev/ttyACM0"},
        )

        class Transport:
            path = "/dev/ttyUSB1"

        # Bare readers carrying stand-in transports: the doubles mimic the
        # real attribute's shape, so the typed assignments are the point.
        rc = Rc522Reader.__new__(Rc522Reader)
        rc.transport = Transport()  # pyright: ignore[reportAttributeAccessIssue]
        self.assertEqual(lane_tags.reader_details(rc), {"type": "rc522", "port": "/dev/ttyUSB1"})
        rc.transport = object()  # pyright: ignore[reportAttributeAccessIssue]
        self.assertEqual(lane_tags.reader_details(rc)["port"], "bridge")

        class Device:
            ident = "1-1.4"

        cc = CcidReader.__new__(CcidReader)
        cc.device = Device()  # pyright: ignore[reportAttributeAccessIssue]
        self.assertEqual(lane_tags.reader_details(cc), {"type": "ccid", "port": "1-1.4"})
        self.assertEqual(lane_tags.reader_details(Reader()), {"type": None, "port": None})


if __name__ == "__main__":
    unittest.main()
