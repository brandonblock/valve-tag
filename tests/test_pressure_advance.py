"""Pressure advance helpers: the pure functions and the shared fakes the
PA tests use. The per-vendor recording and calibration suites went with
their platforms."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lanetag import pressure_advance  # noqa: E402


class WrappingGcode(object):
    """register_command(name, None) removes and returns the handler, as Klipper's does."""

    def __init__(self):
        self.commands = {}
        self.raw = []
        self.info = []
        self.scripts = []
        self.ready_gcode_handlers = self.commands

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

    run_script_from_command = run_script

    def create_gcode_command(self, command, commandline, params):
        gcmd = Gcmd(self, **params)
        gcmd.commandline = commandline
        return gcmd


class Gcmd(object):
    def __init__(self, gcode, **params):
        self.params = dict((k, str(v)) for k, v in params.items())
        self.respond_info = gcode.respond_info

    def get(self, name, default=None):
        return self.params.get(name, default)

    def get_int(self, name, default=None, **kw):
        value = self.params.get(name)
        return default if value is None else int(value)

    def get_command_parameters(self):
        return dict(self.params)


class FakeSpoolman(object):
    def __init__(self, spools, fields=()):
        self.spools = spools
        self.fields = list(fields)
        self.requests = []

    def get_spool(self, spool_id):
        return self.spools[spool_id]

    def request(self, method, path, query=None, body=None):
        self.requests.append((method, path, body))
        if method == "GET" and path == "/v1/field/filament":
            return [{"key": k} for k in self.fields]
        if method == "POST" and path.startswith("/v1/field/filament/"):
            self.fields.append(path.rsplit("/", 1)[1])
        return {}


class FakeSaveVariables(object):
    def __init__(self, variables):
        self.allVariables = variables

    def cmd_SAVE_VARIABLE(self, gcmd):
        import ast
        self.allVariables[gcmd.get("VARIABLE")] = ast.literal_eval(gcmd.get("VALUE"))


def spool(spool_id, filament_id, extra=None):
    return {"id": spool_id, "filament": {"id": filament_id, "extra": extra or {}}}


def attach_spoolman(plugin, spoolman):
    plugin.spoolman = spoolman
    plugin._in_background = lambda fn, *args: fn(*args)
    plugin._post = lambda fn, *args: fn(*args)


class HelpersTest(unittest.TestCase):
    def test_extra_float(self):
        self.assertEqual(pressure_advance.extra_float({"extra": {"pa_x": "0.04"}}, "pa_x"), 0.04)
        self.assertIsNone(pressure_advance.extra_float({"extra": {"pa_x": "\"\""}}, "pa_x"))
        self.assertIsNone(pressure_advance.extra_float({"extra": {"pa_x": "99"}}, "pa_x"))
        self.assertIsNone(pressure_advance.extra_float({}, "pa_x"))

    def test_json_value(self):
        self.assertEqual(json.dumps(0.0315), "0.0315")


class NozzleHelpersTest(unittest.TestCase):
    def test_parse_and_names(self):
        parse = pressure_advance.parse_nozzle
        self.assertEqual(parse("0.6 hf"), (0.6, True))
        self.assertEqual(parse("0.4 standard"), (0.4, False))
        self.assertEqual(parse(".25mm"), (0.25, False))
        self.assertIsNone(parse(""))
        for bad in ("big", "0.4 fast", "9"):
            with self.assertRaises(ValueError):
                parse(bad)
        self.assertEqual(pressure_advance.nozzle_suffix(0.4), "04")
        self.assertEqual(pressure_advance.nozzle_suffix(0.25), "025")
        self.assertEqual(pressure_advance.nozzle_suffix(0.6, True), "06_hf")
        self.assertEqual(pressure_advance.nozzle_label(0.6, True), "0.6 HF")


if __name__ == "__main__":
    unittest.main()
