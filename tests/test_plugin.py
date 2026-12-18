"""The Klipper module against a minimal fake Klipper (generic platform)."""

# The fake Klipper runs on duck-typed doubles and config maps.
# pyright: reportAttributeAccessIssue=false, reportArgumentType=false, reportOptionalSubscript=false, reportOptionalMemberAccess=false

import unittest

from helpers import mime_record, text_record, type2_tag
from valvetag import klipper_plugin


class CommandError(Exception):
    pass


class ConfigError(Exception):
    pass


class FakeReactor:
    NOW = 0.0
    NEVER = 9999999999.0

    def __init__(self):
        self.time = 100.0
        self.timers = []

    def monotonic(self):
        return self.time

    def register_timer(self, callback, waketime=None):
        self.timers.append(callback)
        return callback

    def update_timer(self, timer, waketime):
        pass

    def unregister_timer(self, timer):
        pass

    def register_async_callback(self, callback):
        callback(self.time)


class FakeGcode:
    def __init__(self):
        self.commands = {}
        self.raw = []
        self.info = []
        self.scripts = []
        self.in_command = []

    @property
    def ready_gcode_handlers(self):
        return self.commands

    def register_command(self, name, fn, desc=None):
        if fn is None:
            return self.commands.pop(name, None)
        self.commands[name] = fn

    def respond_raw(self, msg):
        self.raw.append(msg)

    def respond_info(self, msg):
        self.info.append(msg)

    def run_script(self, script):
        self.scripts.append(script)

    def run_script_from_command(self, script):
        self.in_command.append(script)


class FakeGcmd:
    def __init__(self, gcode, **params):
        self.gcode = gcode
        self.params = {k.upper(): str(v) for k, v in params.items()}

    def get(self, name, default=None):
        return self.params.get(name, default)

    def get_int(self, name, default=None, minval=None):
        return int(self.params.get(name, default))

    def get_float(self, name, default=None, minval=None, maxval=None):
        return float(self.params.get(name, default))

    def respond_info(self, msg):
        self.gcode.info.append(msg)

    def error(self, msg):
        return CommandError(msg)


class FakePrinter:
    command_error = CommandError

    def __init__(self, objects):
        self.objects = objects
        self.reactor = FakeReactor()
        self.handlers = {}

    def get_reactor(self):
        return self.reactor

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)

    def register_event_handler(self, event, fn):
        self.handlers[event] = fn

    def add_object(self, name, obj):
        if name in self.objects:
            raise ConfigError(f"Printer object '{name}' already created")
        self.objects[name] = obj


class FakeWebhooks:
    def __init__(self):
        self._remote_methods = {}
        self.calls = []

    def call_remote_method(self, method, **kwargs):
        self.calls.append((method, kwargs))


class FakeConfig:
    error = ConfigError

    def __init__(self, printer, options):
        self.printer = printer
        self.options = options

    def get_printer(self):
        return self.printer

    def get(self, name, default=None):
        return self.options.get(name, default)

    def getint(self, name, default=None, **kw):
        return int(self.options.get(name, default))

    def getfloat(self, name, default=None, **kw):
        return float(self.options.get(name, default))

    def getboolean(self, name, default=None):
        value = self.options.get(name, default)
        return value if isinstance(value, bool) else str(value).lower() in ("1", "true", "yes")

    def getchoice(self, name, choices, default=None):
        return choices[self.options.get(name, default)]

    def get_prefix_sections(self, prefix):
        return []


def make_plugin(options=None):
    gcode = FakeGcode()
    objects = {"gcode": gcode, "webhooks": FakeWebhooks()}
    printer = FakePrinter(objects)
    # No lane_data writes to a Moonraker that is not there.
    options = dict({"lane_data": False}, **(options or {}))
    plugin = klipper_plugin.load_config(FakeConfig(printer, options), "klipper")
    plugin.platform.ready()
    return plugin, gcode, objects


def afc_lanes():
    """Three AFC lanes, for the tests that need a multi-slot world."""

    class Lane:
        def __init__(self, name, prep, spool_id=None):
            self.name, self.prep_state, self.spool_id = name, prep, spool_id
            self.material, self.color = "PLA", "#ff0000"

    class Function:
        def get_current_lane(self):
            return None

    class Afc:
        pass

    afc = Afc()
    afc.lanes = {
        "lane1": Lane("lane1", True),
        "lane2": Lane("lane2", False, 20),
        "lane3": Lane("lane3", False),
    }
    afc.function = Function()
    afc.disable_weight_check = True
    return afc


class PluginTest(unittest.TestCase):
    def scan(self, plugin, text):
        scan = plugin._process(type2_tag(text_record(text)))
        plugin._handle_scan(scan)
        return scan

    def test_lifecycle_check_without_an_assignment_is_quiet(self):
        # The restore hook is optional (the base platform opts out); an
        # unassigned tick stays a no-op there.
        plugin, _, _ = make_plugin()
        plugin._lifecycle_check()
        self.assertFalse(plugin.assigned)

    def test_ignored_while_printing(self):
        plugin, gcode, objects = make_plugin()

        class Stats:
            def get_status(self, eventtime):
                return {"state": "printing"}

        objects["print_stats"] = Stats()
        self.scan(plugin, "PLA:112233")
        self.assertIsNone(plugin.pending)
        self.assertIn("ignored while printing", gcode.info[-1])

    def test_test_scan_command(self):
        plugin, gcode, _ = make_plugin()
        plugin._wait_background = lambda fn, *args: fn(*args)
        gcode.commands["NFC_TEST_SCAN"](FakeGcmd(gcode, TEXT="ABS:010203"))
        self.assertIn("now has ABS #010203", gcode.info[-1])
        self.assertIsNone(plugin.pending)
        gcode.commands["NFC_DUMP"](FakeGcmd(gcode, RAW=1))
        self.assertIn("NDEF text: ABS:010203", gcode.info[-1])

    def test_foreign_spool_id_falls_back_to_uid(self):
        plugin, gcode, objects = make_plugin()
        objects["webhooks"]._remote_methods["spoolman_set_active_spool"] = True
        looked_up = []

        class FakeSpoolman:
            def get_spool(self, spool_id):
                looked_up.append(spool_id)
                raise klipper_plugin.SpoolmanError("no spool")

            def find_spool_by_uid(self, uid):
                return {"id": 12, "filament": {"material": "PLA"}, "extra": {}}

        plugin.spoolman = FakeSpoolman()
        payload = (
            b'{"protocol":"openspool","type":"PLA","color_hex":"0022FF",'
            b'"spool_id":1776053727949617}'
        )
        scan = plugin._process(type2_tag(mime_record("application/json", payload)))
        self.assertEqual(looked_up, [])  # implausible ID not even tried
        self.assertEqual(scan.spool["id"], 12)

    def _spoolman_by_filament(self, spools):
        plugin, gcode, objects = make_plugin()
        objects["webhooks"]._remote_methods["spoolman_set_active_spool"] = True

        class FakeSpoolman:
            def find_spool_by_uid(self, uid):
                return None

            def request(self, method, path, query=None, body=None):
                return spools

        fake = FakeSpoolman()
        from valvetag.spoolman import Spoolman

        fake.find_spools_by_filament = lambda f: Spoolman.find_spools_by_filament(fake, f)
        plugin.spoolman = fake
        payload = b'{"protocol":"openspool","brand":"Snapmaker","type":"PLA","color_hex":"6600CC"}'
        return plugin._process(type2_tag(mime_record("application/json", payload)))

    def test_unbound_tag_matches_spool_by_filament(self):
        violet = {
            "id": 19,
            "extra": {},
            "filament": {"vendor": {"name": "Snapmaker"}, "material": "PLA", "color_hex": "6600cc"},
        }
        red = {
            "id": 6,
            "extra": {},
            "filament": {"vendor": {"name": "Snapmaker"}, "material": "PLA", "color_hex": "E36868"},
        }
        scan = self._spoolman_by_filament([red, violet])
        self.assertEqual(scan.spool["id"], 19)

    def test_several_filament_matches_are_not_guessed(self):
        def spool(n):
            return {
                "id": n,
                "extra": {},
                "filament": {
                    "vendor": {"name": "Snapmaker"},
                    "material": "PLA",
                    "color_hex": "6600CC",
                },
            }

        scan = self._spoolman_by_filament([spool(19), spool(30)])
        self.assertIsNone(scan.spool)
        self.assertIn("2 spools match", scan.spoolman_note)

    def test_native_spoolman_tag_matches(self):
        from valvetag.spoolman import spool_uids

        spool = {
            "id": 76,
            "extra": {},
            "tags": [{"uid": "531c89bc520001", "added": "2026-10-27T20:45:35Z"}],
        }
        self.assertEqual(spool_uids(spool), ["531C89BC520001"])

    def test_bind_links_native_tag_and_card_uids(self):
        from valvetag.spoolman import Spoolman, SpoolmanError

        calls = []

        class Fake(Spoolman):
            def __init__(self, refuse_link=False):
                self.refuse_link = refuse_link

            def request(self, method, path, query=None, body=None):
                calls.append((method, path, body))
                if path.endswith("/tag") and self.refuse_link:
                    raise SpoolmanError("Spoolman: tag already linked to spool 3")
                if path == "/v1/field/spool":
                    return [{"key": "card_uids"}]
                if method == "GET":
                    return []
                return {}

        Fake().bind_uid({"id": 76, "extra": {}, "tags": []}, "53:1c:89:bc:52:00:01")
        self.assertIn(("POST", "/v1/spool/76/tag", {"uid": "531C89BC520001"}), calls)
        self.assertIn(
            ("PATCH", "/v1/spool/76", {"extra": {"card_uids": '"531C89BC520001"'}}), calls
        )
        # Spoolman before 0.27: no tag list, no link attempt.
        del calls[:]
        Fake().bind_uid({"id": 5, "extra": {}}, "04AA")
        self.assertFalse([c for c in calls if c[1].endswith("/tag")])
        # A tag held elsewhere: Card UIDs still written.
        del calls[:]
        Fake(refuse_link=True).bind_uid({"id": 76, "extra": {}, "tags": []}, "04AA")
        self.assertIn(("PATCH", "/v1/spool/76", {"extra": {"card_uids": '"04AA"'}}), calls)
        # Already in card_uids (another app wrote it): only the tag link.
        del calls[:]
        Fake().bind_uid({"id": 2, "extra": {"card_uids": '"04AA"'}, "tags": []}, "04AA")
        self.assertEqual(calls, [("POST", "/v1/spool/2/tag", {"uid": "04AA"})])
        # Linked and in card_uids: nothing to do.
        del calls[:]
        Fake().bind_uid(
            {"id": 2, "extra": {"card_uids": '"04AA"'}, "tags": [{"uid": "04aa"}]}, "04AA"
        )
        self.assertEqual(calls, [])
        # Only in Spoolman's tag list (linked in the Spoolman UI): SpoolLink
        # reads card_uids, so it is still written there.
        del calls[:]
        spool = {"id": 110, "extra": {"card_uids": '""'}, "tags": [{"uid": "04a32658d82a81"}]}
        from valvetag.spoolman import is_bound

        self.assertFalse(is_bound(spool, "04A32658D82A81"))
        Fake().bind_uid(spool, "04A32658D82A81")
        self.assertIn(
            ("PATCH", "/v1/spool/110", {"extra": {"card_uids": '"04A32658D82A81"'}}), calls
        )

    def test_created_spool_links_native_tag(self):
        from valvetag.spoolman import Spoolman
        from valvetag.tag import Filament

        calls = []

        class Fake(Spoolman):
            def __init__(self):
                pass

            def request(self, method, path, query=None, body=None):
                calls.append((method, path, body))
                if path == "/v1/field/spool":
                    return [{"key": "card_uids"}]
                if method == "GET":
                    return []
                if path == "/v1/spool":
                    return {"id": 78, "extra": body["extra"], "tags": []}
                return {"id": 1}

        Fake().create_spool(
            Filament("OpenSpool", material="PLA", color="000000"), "04:ef:f6", "openspool"
        )
        self.assertEqual(
            calls[-1], ("POST", "/v1/spool/78/tag", {"uid": "04EFF6", "format": "openspool"})
        )

    def test_tag_format_matches_lanetag(self):
        from valvetag.spoolman import tag_format
        from valvetag.tag import Filament

        self.assertEqual(
            tag_format("mifare_classic", Filament("Snapmaker", material="PLA")), "snapmaker"
        )
        self.assertEqual(
            tag_format("mifare_classic", Filament("TigerTag", material="PLA")), "tigertag"
        )
        self.assertEqual(tag_format("type2", Filament("Text", material="PLA")), "ntag")
        self.assertEqual(tag_format("type5", None), "iso15693")
        self.assertIsNone(tag_format("unknown", None))

    def test_spool_title_drops_repeated_words(self):
        from valvetag.spoolman import spool_title

        spool = {
            "id": 15,
            "filament": {
                "vendor": {"name": "Snapmaker"},
                "material": "PLA",
                "name": "PLA SnapSpeed",
            },
        }
        self.assertEqual(spool_title(spool), "Snapmaker PLA SnapSpeed")

    def test_bad_mifare_keys(self):
        with self.assertRaises(ConfigError):
            make_plugin({"mifare_keys": "zz"})

    def test_bad_vendor_key(self):
        with self.assertRaises(ConfigError):
            make_plugin({"bambu_key": "00" * 16})

    def test_no_filament_data(self):
        plugin, gcode, _ = make_plugin()
        plugin._handle_scan(plugin._process(type2_tag(b"")))
        self.assertIsNone(plugin.pending)
        self.assertIn("has no filament data", gcode.info[-1])

    def test_scan_gcode_feedback(self):
        plugin, gcode, _ = make_plugin({"scan_gcode": "FLASH_OK", "scan_error_gcode": "FLASH_BAD"})
        self.scan(plugin, "PETG:00FF00")
        plugin._handle_scan(plugin._process(type2_tag(b"")))
        self.assertEqual(gcode.scripts, ["FLASH_OK", "FLASH_BAD"])
        gcode.commands["NFC_DISABLE"](FakeGcmd(gcode))
        self.scan(plugin, "PLA:FF0000")
        # Disabled scans run no feedback at all.
        self.assertEqual(gcode.scripts, ["FLASH_OK", "FLASH_BAD"])


class FakeLaneData:
    def __init__(self):
        self.writes = []

    def write_later(self, slot, info):
        self.writes.append((slot, info))


class FakeSaveVariables:
    def __init__(self, variables):
        self.allVariables = variables


class LaneDataProducerTest(unittest.TestCase):
    """lane_data: auto leaves the record to the producer (lane-status-spec)."""

    def plugin(self, mode="auto", afc=False):
        plugin, _, objects = make_plugin()
        plugin.lane_data_mode = mode
        plugin.lane_data = FakeLaneData()
        objects["save_variables"] = FakeSaveVariables({})
        if afc:
            objects["AFC"] = object()
        return plugin

    def test_auto_yields_to_a_producer(self):
        plugin = self.plugin(afc=True)
        plugin._write_lane_data(1, {"material": "PLA"})
        self.assertEqual(plugin.lane_data.writes, [])

    def test_auto_fills_the_gap(self):
        plugin = self.plugin()
        plugin._write_lane_data(1, {"material": "PLA"})
        self.assertEqual(len(plugin.lane_data.writes), 1)

    def test_always_writes(self):
        plugin = self.plugin(mode="always", afc=True)
        plugin._write_lane_data(1, {"material": "PLA"})
        self.assertEqual(len(plugin.lane_data.writes), 1)

    def test_mode_option(self):
        for value, mode in (
            (True, "auto"),
            (False, "off"),
            ("Always", "always"),
            ("off", "off"),
            (None, "auto"),
        ):
            options = {} if value is None else {"lane_data": value}
            config = FakeConfig(None, options)
            self.assertEqual(klipper_plugin.ValvetagKlipper._lane_data_mode(config), mode)
        with self.assertRaises(ConfigError):
            klipper_plugin.ValvetagKlipper._lane_data_mode(
                FakeConfig(None, {"lane_data": "sometimes"})
            )

    def test_status_names_the_producer(self):
        plugin, gcode, objects = make_plugin()
        plugin.lane_data_mode = "auto"
        objects["AFC"] = object()
        gcmd = FakeGcmd(gcode)
        plugin.cmd_NFC_STATUS(gcmd)
        self.assertIn("lane_data: written by AFC", " ".join(gcode.info))


if __name__ == "__main__":
    unittest.main()
