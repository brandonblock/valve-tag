"""The "qidi" platform: the klipper platform driving the QIDI Box's
external spool (slot 16). The one-toolhead behavior is
test_klipper_platform's."""

import json
import os
import shutil
import tempfile
import unittest

import test_klipper_platform as base
from valvetag import klipper_plugin


class FakeSaveVariables:
    def __init__(self, values):
        self.allVariables = dict(values)


class QidiPlatformTest(unittest.TestCase):
    def catalog(self):
        """A QIDI filament-0.4.json stand-in; its path for filament_db."""
        catalog = {
            "QIDI PLA": {
                "type": "PLA",
                "filament_id": "QFA00",
                "filament_vendor": "QIDI",
                "filament_is_support": False,
            },
            "QIDI PETG": {
                "type": "PETG",
                "filament_id": "QFD03",
                "filament_vendor": "QIDI",
                "filament_is_support": False,
            },
            "Generic PLA": {
                "type": "PLA",
                "filament_id": "QFA90",
                "filament_vendor": "Generic",
                "filament_is_support": False,
            },
            "Generic PETG": {
                "type": "PETG",
                "filament_id": "QFG90",
                "filament_vendor": "Generic",
                "filament_is_support": False,
            },
            "Generic PCTG-CF": {
                "type": "PCTG-CF",
                "filament_id": "QTG90",
                "filament_vendor": "Generic",
                "filament_is_support": False,
            },
        }
        path = os.path.join(tempfile.mkdtemp(prefix="ff_nfc_qidi_"), "filament-0.4.json")
        with open(path, "w") as handle:
            json.dump(catalog, handle)
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        return path

    def make_plugin(self, options=None, vo=False, save_values=None, bind_card_uid=True):
        gcode, webhooks = base.FakeGcode(), base.FakeWebhooks()
        objects = {
            "gcode": gcode,
            "webhooks": webhooks,
            "filament_switch_sensor filament_switch_sensor": base.FakeSensor(),
            "save_variables": FakeSaveVariables(save_values or {}),
        }
        if vo:
            objects["vo_spoolman"] = object()
        printer = base.FakePrinter(objects)
        options = dict(
            {"lane_data": False, "spoolman": False, "filament_db": self.catalog()},
            **(options or {}),
        )
        plugin = klipper_plugin.load_config(base.FakeConfig(printer, options), "qidi")
        plugin.platform.ready()
        plugin.bind_card_uid = bind_card_uid
        return plugin, gcode, webhooks

    def spool_scan(self, plugin, spool_id=20, vendor="Snapmaker", material="PLA", extra=None):
        scan = plugin._process(base.text_tag("PLA:112233"))
        filament: dict[str, object] = {"material": material, "color_hex": "112233"}
        if vendor:
            filament["vendor"] = {"name": vendor}
        scan.spool = {
            "id": spool_id,
            "remaining_weight": 500,
            "extra": extra or {},
            "tags": [],
            "filament": filament,
        }
        return scan

    def slot_id_script(self, gcode):
        return [s for s in gcode.scripts if "SAVE_VARIABLE" in s]

    def test_sensor_default_is_qidis_sensor(self):
        plugin, _, _ = self.make_plugin()
        self.assertEqual(plugin.platform.sensor_name, "filament_switch_sensor")
        self.assertIsNotNone(plugin.platform.sensor)

    def test_migrate_relinks_the_qidi_entry_not_the_generic_one(self):
        # An ff_nfc-era qidi install must relink to the qidi entry file, not
        # the generic stub (defect A from the remnant audit).
        from valvetag.platforms.qidi import QidiPlatform

        self.assertEqual(QidiPlatform.migrate_entry, "qidi")

    def test_scan_assigns_without_prompt(self):
        plugin, gcode, webhooks = self.make_plugin()
        written = []
        plugin._write_lane_data = lambda slot_number, info: written.append((slot_number, info))
        scan = plugin._process(base.text_tag("PETG:00FF00"))
        self.assertEqual(plugin._handle_scan(scan), "assigned")
        self.assertFalse(any("prompt_begin" in r for r in gcode.raw))
        self.assertEqual(
            self.slot_id_script(gcode),
            [
                "SAVE_VARIABLE VARIABLE=filament_slot16 VALUE='\"QFG90\"'",
                "SAVE_VARIABLE VARIABLE=color_slot16 VALUE=\"['00FF00']\"",
            ],
        )
        self.assertEqual((written[0][0], written[0][1]["material"]), (1, "PETG"))
        self.assertEqual(webhooks.calls, [("spoolman_set_active_spool", {"spool_id": None})])
        self.assertIn("external spool", gcode.info[-1])

    def test_spool_extra_field_wins(self):
        plugin, gcode, _ = self.make_plugin(bind_card_uid=False)
        self.assertEqual(
            plugin._handle_scan(self.spool_scan(plugin, extra={"qidi_filament_id": "QFB91"})),
            "assigned",
        )
        self.assertEqual(
            self.slot_id_script(gcode),
            [
                "SAVE_VARIABLE VARIABLE=filament_slot16 VALUE='\"QFB91\"'",
                "SAVE_VARIABLE VARIABLE=color_slot16 VALUE=\"['112233']\"",
            ],
        )

    def test_quoted_extra_field_id_is_cleaned(self):
        # A spool whose qidi_filament_id carries its own quotes ('"QFT02"'
        # on a fleet spool): wrapped blind, the SAVE_VARIABLE VALUE arrives
        # doubly quoted, and Valve Oil's fast save shuts klippy down over
        # the unparsable literal (2026-12-17 crash). Clean it to the bare
        # id so the write is singly quoted.
        plugin, gcode, _ = self.make_plugin(bind_card_uid=False)
        scan = self.spool_scan(plugin, extra={"qidi_filament_id": '"QFT02"'})
        self.assertEqual(plugin._handle_scan(scan), "assigned")
        self.assertEqual(plugin.platform.filament_id, "QFT02")
        self.assertIn(
            "SAVE_VARIABLE VARIABLE=filament_slot16 VALUE='\"QFT02\"'",
            self.slot_id_script(gcode),
        )

    def test_quoted_catalog_id_is_cleaned(self):
        path = self.catalog()
        with open(path, "w") as handle:
            json.dump(
                {"Odd": {"type": "PLA", "filament_id": '"QFX01"', "filament_vendor": "QIDI"}},
                handle,
            )
        plugin, _, _ = self.make_plugin({"filament_db": path}, bind_card_uid=False)
        scan = self.spool_scan(plugin, vendor="QIDI")
        self.assertEqual(plugin.platform.qidi_id(scan), "QFX01")

    def test_untameable_id_falls_through_to_the_catalog(self):
        # An id with quoting that cleaning cannot remove is skipped, and
        # the catalog still gets its chance (here: Generic PLA QFA90).
        plugin, gcode, _ = self.make_plugin(bind_card_uid=False)
        scan = self.spool_scan(plugin, extra={"qidi_filament_id": 'QFT"02"X'})
        self.assertEqual(plugin._handle_scan(scan), "assigned")
        self.assertIn("VALUE='\"QFA90\"'", self.slot_id_script(gcode)[0])

    def test_untameable_id_with_no_catalog_match_still_binds(self):
        # No usable id anywhere: the no-ID path (slot 16 keeps its
        # filament, no SAVE_VARIABLE) but the Spoolman binding runs.
        plugin, gcode, webhooks = self.make_plugin(vo=True, bind_card_uid=False)
        scan = self.spool_scan(plugin, material="ABS-X69", extra={"qidi_filament_id": 'QFT"02"X'})
        self.assertEqual(plugin._handle_scan(scan), "assigned")
        self.assertEqual(self.slot_id_script(gcode), [])
        self.assertIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=20", gcode.scripts)
        self.assertTrue(any("no QIDI filament ID" in m for m in gcode.info))

    def test_exact_vendor_and_material(self):
        plugin, gcode, _ = self.make_plugin(bind_card_uid=False)
        self.assertEqual(plugin._handle_scan(self.spool_scan(plugin, vendor="QIDI")), "assigned")
        self.assertIn("VALUE='\"QFA00\"'", self.slot_id_script(gcode)[0])

    def test_generic_fallback_for_a_foreign_vendor(self):
        plugin, gcode, _ = self.make_plugin(bind_card_uid=False)
        self.assertEqual(plugin._handle_scan(self.spool_scan(plugin)), "assigned")
        self.assertIn("VALUE='\"QFA90\"'", self.slot_id_script(gcode)[0])

    def test_decorated_materials_reach_the_generic_entry(self):
        for material, expected in (("PLA SILK", "QFA90"), ("PLA+", "QFA90"), ("PCTG-CF", "QTG90")):
            plugin, gcode, _ = self.make_plugin(bind_card_uid=False)
            scan = self.spool_scan(plugin, material=material)
            self.assertEqual(plugin._handle_scan(scan), "assigned", material)
            self.assertIn(f"VALUE='\"{expected}\"'", self.slot_id_script(gcode)[0], material)

    # Mid-print rebinds: scan_while_printing must not let a stray tap
    # switch spools. An unload or runout pulls filament past the toolhead
    # sensor; only that evidence - or tapping the spool already bound -
    # may rebind mid-print.

    def printing_plugin(self, **options):
        plugin, gcode, webhooks = self.make_plugin(
            {"scan_while_printing": True, **options}, bind_card_uid=False
        )
        plugin.printer.objects["print_stats"] = type(
            "S", (), {"get_status": lambda self, t: {"state": "printing"}}
        )()
        return plugin, gcode, webhooks

    def bind(self, plugin, gcode, spool_id=20):
        self.assertEqual(
            plugin._handle_scan(self.spool_scan(plugin, spool_id=spool_id, vendor="QIDI")),
            "assigned",
        )
        gcode.scripts.clear()  # judge only what the tap under test writes

    def test_mid_print_tap_without_a_swap_is_ignored(self):
        plugin, gcode, _ = self.printing_plugin()
        self.bind(plugin, gcode)  # spool 20, bound at the fake reactor's T=100
        plugin.platform._last_empty = None
        outcome = plugin._handle_scan(self.spool_scan(plugin, spool_id=21, vendor="QIDI"))
        self.assertEqual(outcome, "printing")
        self.assertEqual(self.slot_id_script(gcode), [])  # slot 16 untouched
        self.assertEqual(plugin.assigned_spool_id, 20)
        self.assertTrue(any("no unload or runout" in m for m in gcode.info))

    def test_mid_print_tap_after_a_runout_rebinds(self):
        plugin, gcode, _ = self.printing_plugin()
        self.bind(plugin, gcode)
        plugin.platform._last_empty = 150.0  # the runout, after the bind
        outcome = plugin._handle_scan(self.spool_scan(plugin, spool_id=21, vendor="QIDI"))
        self.assertEqual(outcome, "assigned")
        self.assertIn("VALUE='\"QFA00\"'", self.slot_id_script(gcode)[0])
        self.assertEqual(plugin.assigned_spool_id, 21)

    def test_mid_print_tap_of_the_bound_spool_is_a_refresh(self):
        plugin, gcode, _ = self.printing_plugin()
        self.bind(plugin, gcode)
        plugin.platform._last_empty = None
        outcome = plugin._handle_scan(self.spool_scan(plugin, spool_id=20, vendor="QIDI"))
        self.assertEqual(outcome, "assigned")
        self.assertFalse(any("no unload or runout" in m for m in gcode.info))

    def test_evidence_from_before_the_bind_does_not_rebind(self):
        plugin, gcode, _ = self.printing_plugin()
        plugin.platform._last_empty = 50.0  # the unload that loaded spool 20
        self.bind(plugin, gcode)
        plugin._handle_scan(self.spool_scan(plugin, spool_id=21, vendor="QIDI"))
        self.assertEqual(self.slot_id_script(gcode), [])
        self.assertTrue(any("no unload or runout" in m for m in gcode.info))

    def test_mid_print_tap_with_no_binding_assigns(self):
        plugin, gcode, _ = self.printing_plugin()
        outcome = plugin._handle_scan(self.spool_scan(plugin, spool_id=21, vendor="QIDI"))
        self.assertEqual(outcome, "assigned")
        self.assertEqual(plugin.assigned_spool_id, 21)

    def test_sensor_empty_now_rebinds_mid_swap(self):
        # A tap taken while the filament is out: the swap is happening now.
        plugin, gcode, _ = self.printing_plugin()
        self.bind(plugin, gcode)
        plugin.platform._last_empty = None
        sensor = plugin.printer.objects["filament_switch_sensor filament_switch_sensor"]
        sensor.runout_helper = type("H", (), {"filament_present": False})()
        outcome = plugin._handle_scan(self.spool_scan(plugin, spool_id=21, vendor="QIDI"))
        self.assertEqual(outcome, "assigned")

    def test_paused_prints_gate_the_same_way(self):
        plugin, gcode, _ = self.printing_plugin()
        self.bind(plugin, gcode)
        plugin.printer.objects["print_stats"] = type(
            "S", (), {"get_status": lambda self, t: {"state": "paused"}}
        )()
        plugin.platform._last_empty = None
        plugin._handle_scan(self.spool_scan(plugin, spool_id=21, vendor="QIDI"))
        self.assertEqual(self.slot_id_script(gcode), [])

    def test_the_watch_records_empties_during_prints_only(self):
        # Idle empties are just an unloaded printer; only a print or pause
        # with the filament out is swap evidence.
        plugin, _, _ = self.printing_plugin()
        platform = plugin.platform
        sensor = plugin.printer.objects["filament_switch_sensor filament_switch_sensor"]
        platform.note_filament()
        self.assertIsNone(platform._last_empty)
        sensor.runout_helper = type("H", (), {"filament_present": False})()
        platform.note_filament()
        self.assertIsNotNone(platform._last_empty)
        plugin.printer.objects["print_stats"] = type(
            "S", (), {"get_status": lambda self, t: {"state": "standby"}}
        )()
        platform._last_empty = None
        platform.note_filament()
        self.assertIsNone(platform._last_empty)

    def test_unknown_material_warns_and_keeps_slot_16(self):
        plugin, gcode, webhooks = self.make_plugin(bind_card_uid=False)
        scan = self.spool_scan(plugin, material="ABS-X69")
        self.assertEqual(plugin._handle_scan(scan), "assigned")
        self.assertEqual(self.slot_id_script(gcode), [])
        self.assertTrue(any("no QIDI filament ID" in m for m in gcode.info))
        self.assertEqual(webhooks.calls, [("spoolman_set_active_spool", {"spool_id": 20})])

    def test_missing_catalog_keeps_slot_16(self):
        plugin, gcode, _ = self.make_plugin(
            {"filament_db": "/nonexistent/filament-0.4.json"}, bind_card_uid=False
        )
        self.assertEqual(plugin._handle_scan(self.spool_scan(plugin)), "assigned")
        self.assertEqual(self.slot_id_script(gcode), [])

    def test_extra_field_needs_no_catalog(self):
        plugin, gcode, _ = self.make_plugin(
            {"filament_db": "/nonexistent/filament-0.4.json"}, bind_card_uid=False
        )
        scan = self.spool_scan(plugin, extra={"qidi_filament_id": "QFB91"})
        self.assertEqual(plugin._handle_scan(scan), "assigned")
        self.assertIn(
            "SAVE_VARIABLE VARIABLE=filament_slot16 VALUE='\"QFB91\"'", self.slot_id_script(gcode)
        )

    def vo_library(self):
        """A trim of the real VO filament library (26.12.14.1, Max 4):
        an object keyed by display name, entries carrying type,
        filament_id and filament_vendor."""
        library = {
            "QIDI PLA Basic": {
                "type": "PLA",
                "filament_id": "QFA00",
                "filament_vendor": "QIDI",
            },
            "HATCHBOX PLA": {
                "type": "PLA",
                "filament_id": "QFH12",
                "filament_vendor": "HATCHBOX",
            },
            "3D Fuel PCTG": {
                "type": "PCTG",
                "filament_id": "QFT02",
                "filament_vendor": "3D Fuel",
            },
            "Generic PLA": {
                "type": "PLA",
                "filament_id": "QFA90",
                "filament_vendor": "Generic",
            },
            "Generic PLA Silk": {
                "type": "PLA",
                "filament_id": "QFA92",
                "filament_vendor": "Generic",
            },
        }
        path = os.path.join(tempfile.mkdtemp(prefix="ff_nfc_vo_"), "qidi-filaments.json")
        with open(path, "w") as handle:
            json.dump(library, handle)
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        return path

    def test_real_valve_oil_library_shape_resolves(self):
        # Pin of VO 26.12.14.1's qidi-filaments.json (what the touchscreen
        # reads): an object keyed by display name. Vendor matching is
        # case-insensitive on both sides, unknown vendors land on the
        # Generic template, and "PLA SILK" folds to the plain Generic PLA.
        plugin, _, _ = self.make_plugin({"filament_db": self.vo_library()}, bind_card_uid=False)
        platform = plugin.platform
        self.assertEqual(platform.qidi_id(self.spool_scan(plugin, vendor="QIDI")), "QFA00")
        self.assertEqual(platform.qidi_id(self.spool_scan(plugin, vendor="HATCHBOX")), "QFH12")
        self.assertEqual(
            platform.qidi_id(self.spool_scan(plugin, vendor="3D Fuel", material="PCTG")), "QFT02"
        )
        self.assertEqual(platform.qidi_id(self.spool_scan(plugin, vendor="Overture")), "QFA90")
        self.assertEqual(platform.qidi_id(self.spool_scan(plugin, material="PLA SILK")), "QFA90")

    def test_catalog_rereads_when_the_library_changes(self):
        # A material added on VO's Filaments page rewrites the library
        # file; the resolver picks it up without a klippy restart.
        path = self.vo_library()
        plugin, _, _ = self.make_plugin({"filament_db": path}, bind_card_uid=False)
        platform = plugin.platform
        # Before the addition: an unknown vendor lands on the Generic PLA
        # template. After: the new vendor entry wins for "Prusa".
        self.assertEqual(platform.qidi_id(self.spool_scan(plugin, vendor="Prusa")), "QFA90")
        with open(path) as handle:
            library = json.load(handle)
        library["Prusa PLA"] = {
            "type": "PLA",
            "filament_id": "QFR10",
            "filament_vendor": "Prusa",
        }
        with open(path, "w") as handle:
            json.dump(library, handle)
        os.utime(path)
        self.assertEqual(platform.qidi_id(self.spool_scan(plugin, vendor="Prusa")), "QFR10")

    def test_vo_spoolman_takes_the_binding(self):
        plugin, gcode, webhooks = self.make_plugin(vo=True, bind_card_uid=False)
        self.assertEqual(plugin._handle_scan(self.spool_scan(plugin)), "assigned")
        self.assertIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=20", gcode.scripts)
        self.assertEqual(webhooks.calls, [])

    def test_a_tag_without_a_spool_clears(self):
        plugin, gcode, webhooks = self.make_plugin(vo=True)
        self.assertEqual(
            plugin._handle_scan(plugin._process(base.text_tag("PLA:112233"))), "assigned"
        )
        self.assertIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        plugin, _, webhooks = self.make_plugin()
        self.assertEqual(
            plugin._handle_scan(plugin._process(base.text_tag("PLA:112233"))), "assigned"
        )
        self.assertEqual(webhooks.calls, [("spoolman_set_active_spool", {"spool_id": None})])

    def test_slot_word_and_label(self):
        plugin, _, _ = self.make_plugin()
        slots = plugin._slots()
        self.assertEqual(plugin._slot_label(slots, 1), "The external spool")
        self.assertEqual(plugin.platform.slot_word(slots), "external spool")

    def test_status_lines_name_the_qidi_id(self):
        plugin, _, _ = self.make_plugin(bind_card_uid=False)
        plugin._handle_scan(self.spool_scan(plugin, vendor="QIDI"))
        self.assertIn("External spool (slot 16): QIDI QFA00", plugin.platform.status_lines())

    def test_nfc_clear_deregisters_through_vo(self):
        plugin, gcode, webhooks = self.make_plugin(vo=True, bind_card_uid=False)
        self.assertEqual(plugin._handle_scan(self.spool_scan(plugin)), "assigned")
        self.assertIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=20", gcode.scripts)
        self.assertTrue(plugin.assigned)
        gcode.commands["NFC_CLEAR"](base.FakeGcmd())
        self.assertIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        self.assertEqual(webhooks.calls, [("spoolman_set_active_spool", {"spool_id": None})])
        self.assertFalse(plugin.assigned)

    def test_out_of_band_preset_edit_is_flagged(self):
        plugin, _, _ = self.make_plugin(
            vo=True, save_values={"filament_slot16": "'QFA90'"}, bind_card_uid=False
        )
        plugin._handle_scan(self.spool_scan(plugin))
        self.assertIsNone(plugin.platform.state_event(True))
        variables = plugin.printer.objects["save_variables"].allVariables
        variables["filament_slot16"] = "'QFG91'"  # edited outside valve-tag
        self.assertEqual(plugin.platform.state_event(True), "edited")
        self.assertIsNone(plugin.platform.state_event(False))  # unassigned: silent

    def test_lifecycle_check_clears_on_the_edit(self):
        plugin, gcode, webhooks = self.make_plugin(
            vo=True, save_values={"filament_slot16": "'QFA90'"}, bind_card_uid=False
        )
        plugin._handle_scan(self.spool_scan(plugin))
        variables = plugin.printer.objects["save_variables"].allVariables
        variables["filament_slot16"] = "'QFG91'"
        plugin._lifecycle_check()
        self.assertIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        self.assertFalse(plugin.assigned)

    def test_no_id_scan_does_not_flag_a_saved_preset(self):
        # The scan wrote no slot 16 ID, so a stale saved ID is not the
        # plugin's preset to judge.
        plugin, _, _ = self.make_plugin(
            vo=True, save_values={"filament_slot16": "'QFA90'"}, bind_card_uid=False
        )
        self.assertEqual(
            plugin._handle_scan(self.spool_scan(plugin, material="ABS-X69")), "assigned"
        )
        self.assertIsNone(plugin.platform.filament_id)
        self.assertIsNone(plugin.platform.state_event(True))

    def test_lifecycle_check_ignores_a_stale_preset_without_an_id(self):
        plugin, gcode, _ = self.make_plugin(
            vo=True, save_values={"filament_slot16": "'QFA90'"}, bind_card_uid=False
        )
        plugin._handle_scan(self.spool_scan(plugin, material="ABS-X69"))
        self.assertTrue(plugin.assigned)
        plugin._lifecycle_check()
        self.assertTrue(plugin.assigned)
        self.assertNotIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)

    # Restarts: VO's slot 16 binding survives klippy restarts in
    # save_variables; the plugin's in-memory assignment does not. The
    # lifecycle poll must re-derive the assignment from the persisted
    # binding, or an unload after a restart never clears.

    def make_restart_plugin(self, save_values, loaded=True):
        plugin, gcode, webhooks = self.make_plugin(vo=True, save_values=save_values)
        if not loaded:
            self.unload(plugin)
        return plugin, gcode, webhooks

    def unload(self, plugin):
        sensor = plugin.printer.objects["filament_switch_sensor filament_switch_sensor"]
        sensor.runout_helper = type("H", (), {"filament_present": False})()

    def test_restart_arms_the_unload_clear(self):
        # Bound before the restart, filament still loaded at boot: the
        # unload after the restart must clear through VO with no new tap.
        plugin, gcode, _ = self.make_restart_plugin(
            {"filament_slot16": "'QFG90'", "vo_spoolman_spools": {"slot16": 9}}
        )
        plugin._lifecycle_check()  # arms; filament in
        self.assertNotIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        self.unload(plugin)
        plugin._lifecycle_check()
        self.assertIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        self.assertFalse(plugin.assigned)
        self.assertTrue(any("filament unloaded" in m for m in gcode.info))

    def test_restart_after_the_unload_clears_at_once(self):
        # The unload happened while klippy was down: empty sensor with the
        # binding in force at boot. Two ticks, so one empty boot sample
        # does not clear on its own.
        plugin, gcode, _ = self.make_restart_plugin(
            {"vo_spoolman_spools": {"slot16": 9}}, loaded=False
        )
        plugin._lifecycle_check()
        self.assertNotIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        plugin._lifecycle_check()
        self.assertIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        self.assertFalse(plugin.assigned)

    def test_no_persisted_binding_stays_disarmed(self):
        plugin, gcode, _ = self.make_restart_plugin({}, loaded=False)
        plugin._lifecycle_check()
        plugin._lifecycle_check()
        self.assertNotIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        self.assertFalse(plugin.assigned)

    def test_box_mode_leaves_bindings_to_vo(self):
        plugin, gcode, _ = self.make_restart_plugin(
            {"vo_spoolman_spools": {"slot16": 9}, "enable_box": 1}, loaded=False
        )
        plugin._lifecycle_check()
        plugin._lifecycle_check()
        self.assertNotIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)

    def test_manual_clear_stays_disarmed(self):
        # NFC_CLEAR zeroed the persisted binding (VO saves on SPOOL=0); the
        # ticks after it must not re-arm from the preset.
        plugin, gcode, _ = self.make_restart_plugin(
            {"filament_slot16": "'QFG90'", "vo_spoolman_spools": {"slot16": 9}}
        )
        plugin._lifecycle_check()  # arms from the binding
        self.assertTrue(plugin.assigned)
        gcode.commands["NFC_CLEAR"](base.FakeGcmd())
        variables = plugin.printer.objects["save_variables"].allVariables
        variables["vo_spoolman_spools"] = {}  # VO's SAVE_VARIABLE side effect
        gcode.scripts.clear()
        plugin._lifecycle_check()
        plugin._lifecycle_check()
        self.assertNotIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        self.assertFalse(plugin.assigned)

    def test_restored_unload_fires_once(self):
        # A VO save that lags (or fails) cannot re-fire the clear every
        # poll: the unload releases once, a fresh load or tap re-arms.
        plugin, gcode, _ = self.make_restart_plugin(
            {"vo_spoolman_spools": {"slot16": 9}}, loaded=False
        )
        plugin._lifecycle_check()
        plugin._lifecycle_check()
        self.assertEqual(gcode.scripts.count("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0"), 1)
        plugin._lifecycle_check()
        self.assertEqual(gcode.scripts.count("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0"), 1)
        self.assertFalse(plugin.assigned)

    def test_without_a_sensor_the_binding_never_arms(self):
        plugin, gcode, _ = self.make_restart_plugin(
            {"vo_spoolman_spools": {"slot16": 9}}, loaded=False
        )
        plugin.platform.sensor = None
        plugin._lifecycle_check()
        plugin._lifecycle_check()
        self.assertNotIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        self.assertFalse(plugin.assigned)

    def test_restored_clear_waits_out_a_print(self):
        # A boot into a power-loss-resumed print: nothing clears while
        # printing, the unload clears once the printer is idle again.
        plugin, gcode, _ = self.make_restart_plugin(
            {"vo_spoolman_spools": {"slot16": 9}}, loaded=False
        )
        stats = type("S", (), {"get_status": lambda self, t: {"state": "printing"}})()
        plugin.printer.objects["print_stats"] = stats
        plugin._lifecycle_check()
        plugin._lifecycle_check()
        self.assertNotIn("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0", gcode.scripts)
        plugin.printer.objects["print_stats"] = type(
            "S", (), {"get_status": lambda self, t: {"state": "standby"}}
        )()
        plugin._lifecycle_check()  # pending: one empty sample
        plugin._lifecycle_check()  # still empty: the unload
        self.assertEqual(gcode.scripts.count("VO_SPOOLMAN_SLOT SLOT=16 SPOOL=0"), 1)


if __name__ == "__main__":
    unittest.main()
