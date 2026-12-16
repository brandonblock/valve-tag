#!/usr/bin/env python3
"""Offline tests for patch_catalog_from_spoolman.py.

Every test runs the real CLI with ``--host ""`` against a local catalog
fixture and a loopback Spoolman stub, so no test can reach a printer.
They pin the additive-only invariant, the stock serialization format,
distinct-ID allocation across aliased materials, and the flexibility
flags (--alias, --material, --nozzle).
"""

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "tools" / "patch_catalog_from_spoolman.py"


def base_catalog():
    """Two Generic templates; extra fields must survive cloning untouched."""
    petg = {
        "type": "PETG",
        "filament_id": "QFA91",
        "filament_vendor": "Generic",
        "nozzle_temperature": [220, 250],
        "chamber_temperatures": ["0", "0"],
        "filament_dev_ams_drying_temperature": ["65", "8h"],
    }
    abs_ = dict(petg, type="ABS", filament_id="QFB91", nozzle_temperature=[240, 270])
    return {"Generic PETG": petg, "Generic ABS": abs_}


def spool(material, vendor="Generic", temp=None):
    out = {"material": material, "vendor": {"name": vendor}}
    if temp is not None:
        out["settings_extruder_temp"] = temp
    return out


class SpoolmanStub:
    """Serves one JSON document on loopback, Spoolman-shaped."""

    def __init__(self, filaments):
        self.filaments = filaments
        holder = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(holder.filaments).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class CliTestCase(unittest.TestCase):
    # Each suite's setUp installs its own stub.
    stub: SpoolmanStub

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.catalog_path = self.dir / "filament-0.4.json"
        self.catalog_path.write_text(
            json.dumps(base_catalog(), ensure_ascii=False, indent=2) + "\n"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *extra, catalog=None):
        catalog = catalog or self.catalog_path
        cmd = [
            sys.executable,
            str(SCRIPT),
            "--host",
            "",
            "--spoolman",
            self.stub.url,
            "--catalog",
            str(catalog),
            "--out",
            str(self.dir / "proposal.json"),
        ]
        cmd.extend(extra)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)

    def proposal(self):
        return json.loads((self.dir / "proposal.json").read_text())


class TargetGuardTests(CliTestCase):
    """The port's one new behavior: no target, no run."""

    def setUp(self):
        super().setUp()
        # --catalog mode still fetches filaments, so the run_cli path needs a stub.
        self.stub = SpoolmanStub([])

    def tearDown(self):
        self.stub.stop()
        super().tearDown()

    def test_no_target_refuses_without_touching_anything(self):
        before = self.catalog_path.read_bytes()
        cmd = [sys.executable, str(SCRIPT), "--out", str(self.dir / "proposal.json")]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no target", result.stderr + result.stdout)
        self.assertEqual(self.catalog_path.read_bytes(), before)
        self.assertFalse((self.dir / "proposal.json").exists())

    def test_catalog_alone_satisfies_the_guard(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)


class IdAllocationTests(CliTestCase):
    def setUp(self):
        super().setUp()
        self.stub = SpoolmanStub([spool("ASA", temp=250), spool("HIPS", temp=230)])

    def tearDown(self):
        self.stub.stop()
        super().tearDown()

    def test_distinct_ids_when_two_materials_share_a_template_letter(self):
        """ASA and HIPS both clone ABS (B group); they must not share an ID."""
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        additions = self.proposal()["additions"]
        ids = {e["filament_id"] for e in additions.values()}
        self.assertEqual(len(ids), 2, additions)
        for fid in ids:
            self.assertEqual(fid[2], "B")
            self.assertTrue(fid.endswith(("92", "93")), additions)

    def test_temperature_window_from_spool_max(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        asa = self.proposal()["additions"]["Generic ASA"]
        self.assertEqual(asa["nozzle_temperature"], [240, 260])

    def test_cloned_fields_carry_template_values(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        asa = self.proposal()["additions"]["Generic ASA"]
        self.assertEqual(asa["chamber_temperatures"], ["0", "0"])
        self.assertEqual(asa["filament_dev_ams_drying_temperature"], ["65", "8h"])
        self.assertEqual(asa["type"], "ASA")


class ProposalPolicyTests(CliTestCase):
    def setUp(self):
        super().setUp()
        self.stub = SpoolmanStub(
            [
                spool("ASA", vendor="3D Fuel", temp=250),
                spool("PCTG", vendor="Generic", temp=240),
                spool("Nylon", vendor="Generic", temp=250),
            ]
        )
        # The live catalog already expresses PCTG, so it is representable.
        catalog = base_catalog()
        catalog["3D Fuel PCTG"] = {
            "type": "PCTG",
            "filament_id": "QFA92",
            "filament_vendor": "3D Fuel",
            "nozzle_temperature": [230, 260],
        }
        self.catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n")

    def tearDown(self):
        self.stub.stop()
        super().tearDown()

    def test_vendor_policy_any_uses_fleet_vendor(self):
        result = self.run_cli("--vendor-policy", "any")
        self.assertEqual(result.returncode, 0, result.stderr)
        additions = self.proposal()["additions"]
        self.assertIn("3D-Fuel ASA", additions)
        self.assertEqual(additions["3D-Fuel ASA"]["filament_vendor"], "3D Fuel")

    def test_vendor_policy_generic_default(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        additions = self.proposal()["additions"]
        self.assertIn("Generic ASA", additions)
        self.assertEqual(additions["Generic ASA"]["filament_vendor"], "Generic")

    def test_representable_material_not_proposed(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = self.proposal()
        self.assertNotIn("PCTG", json.dumps(data["additions"]))
        self.assertNotIn("PCTG", data["skipped_no_sane_neighbor"])

    def test_unknown_material_reported_skipped(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("NYLON", self.proposal()["skipped_no_sane_neighbor"])

    def test_material_filter_limits_additions(self):
        result = self.run_cli("--material", "ASA")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = self.proposal()
        self.assertEqual(sorted(data["additions"]), ["Generic ASA"])
        self.assertNotIn("NYLON", json.dumps(data))

    def test_alias_flag_extends_template_map(self):
        self.stub.filaments.append(spool("TPU", temp=230))
        result = self.run_cli("--material", "TPU", "--alias", "TPU=PETG")
        self.assertEqual(result.returncode, 0, result.stderr)
        additions = self.proposal()["additions"]
        self.assertIn("Generic TPU", additions)
        self.assertEqual(additions["Generic TPU"]["filament_id"], "QFA93")


class ApplyTests(CliTestCase):
    def setUp(self):
        super().setUp()
        self.stub = SpoolmanStub([spool("ASA", temp=250), spool("HIPS", temp=230)])
        self.original = self.catalog_path.read_bytes()

    def tearDown(self):
        self.stub.stop()
        super().tearDown()

    def test_local_apply_adds_entries_with_backup_and_stock_format(self):
        result = self.run_cli("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        backup = self.dir / "filament-0.4.json.pre-valvetag"
        self.assertTrue(backup.exists())
        self.assertEqual(backup.read_bytes(), self.original)
        body = self.catalog_path.read_text()
        self.assertTrue(body.endswith("\n"), "stock format has a trailing newline")
        self.assertIn('\n  "Generic ASA"', body, "stock format is indent-2")
        merged = json.loads(self.original)
        merged.update(self.proposal()["additions"])
        self.assertEqual(json.loads(body), merged)

    def test_apply_is_idempotent_and_backup_preserved(self):
        self.assertEqual(self.run_cli("--apply").returncode, 0)
        backup = self.dir / "filament-0.4.json.pre-valvetag"
        once = backup.read_bytes()
        result = self.run_cli("--apply")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(backup.read_bytes(), once)
        again = self.run_cli()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.proposal()["additions"], {})

    def test_nozzle_files_patch_with_same_ids(self):
        other = self.dir / "filament-0.6.json"
        other.write_bytes(self.original)
        result = self.run_cli("--apply", "--nozzle", "0.4,0.6")
        self.assertEqual(result.returncode, 0, result.stderr)
        by_file = {}
        for name in ("filament-0.4.json", "filament-0.6.json"):
            body = json.loads((self.dir / name).read_text())
            self.assertTrue((self.dir / (name + ".pre-valvetag")).exists(), name)
            self.assertTrue((self.dir / name).read_text().endswith("\n"), name)
            by_file[name] = {
                k: v["filament_id"] for k, v in body.items() if k not in base_catalog()
            }
        self.assertEqual(by_file["filament-0.4.json"], by_file["filament-0.6.json"])
        self.assertEqual(len(by_file["filament-0.4.json"]), 2)


class VendorVariantTests(CliTestCase):
    """--vendor-variants: distinct entries for fleet (vendor, material) pairs
    whose material the catalog already knows."""

    def setUp(self):
        super().setUp()
        self.stub = SpoolmanStub([spool("PETG", vendor="SUNLU", temp=230)])

    def tearDown(self):
        self.stub.stop()
        super().tearDown()

    def test_vendor_variant_added_for_representable_material(self):
        result = self.run_cli("--vendor-variants")
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = self.proposal()["additions"]["SUNLU PETG"]
        self.assertEqual(entry["type"], "PETG")
        self.assertEqual(entry["filament_vendor"], "SUNLU")
        self.assertEqual(entry["filament_id"], "QFA92")
        self.assertEqual(entry["nozzle_temperature"], [220, 240])
        self.assertEqual(entry["chamber_temperatures"], ["0", "0"])

    def test_variants_absent_without_flag(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.proposal()["additions"], {})

    def test_variant_idempotent_after_apply(self):
        self.assertEqual(self.run_cli("--vendor-variants", "--apply").returncode, 0)
        self.assertEqual(self.run_cli("--vendor-variants").returncode, 0)
        self.assertEqual(self.proposal()["additions"], {})

    def test_existing_vendor_pair_not_reproposed(self):
        catalog = base_catalog()
        catalog["SUNLU PETG"] = {
            "type": "PETG",
            "filament_id": "QFA92",
            "filament_vendor": "SUNLU",
            "nozzle_temperature": [220, 240],
        }
        self.catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n")
        result = self.run_cli("--vendor-variants")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.proposal()["additions"], {})

    def test_generic_vendor_spools_get_no_variant(self):
        self.stub.filaments = [spool("PETG", vendor="Generic", temp=230)]
        result = self.run_cli("--vendor-variants")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.proposal()["additions"], {})

    def test_variant_temps_prefer_vendor_spools(self):
        self.stub.filaments = [
            spool("PETG", vendor="SUNLU", temp=230),
            spool("PETG", vendor="Bambu Lab", temp=260),
        ]
        result = self.run_cli("--vendor-variants")
        self.assertEqual(result.returncode, 0, result.stderr)
        additions = self.proposal()["additions"]
        self.assertEqual(additions["SUNLU PETG"]["nozzle_temperature"], [220, 240])
        self.assertEqual(additions["Bambu-Lab PETG"]["nozzle_temperature"], [250, 270])

    def test_multiword_vendor_display_label(self):
        """The Client splits the entry key at the first space, so a multi-word
        vendor's label must carry no space; filament_vendor stays true."""
        self.stub.filaments = [spool("PCTG", vendor="3D Fuel", temp=250)]
        result = self.run_cli("--vendor-policy", "any")
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = self.proposal()["additions"]["3D-Fuel PCTG"]
        self.assertEqual(entry["filament_vendor"], "3D Fuel")
        self.assertEqual(entry["filament_id"], "QFA92")

    def test_multiword_vendor_variant_label(self):
        self.stub.filaments = [spool("PETG", vendor="3D Fuel", temp=240)]
        result = self.run_cli("--vendor-variants")
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = self.proposal()["additions"]["3D-Fuel PETG"]
        self.assertEqual(entry["filament_vendor"], "3D Fuel")
        self.assertEqual(entry["type"], "PETG")


class RenameTests(CliTestCase):
    """--rename swaps the key of an entry this tool added, keeping every
    field; reviewed operation, additive invariant holds for the rest."""

    def setUp(self):
        super().setUp()
        self.stub = SpoolmanStub([])
        catalog = base_catalog()
        catalog["3D Fuel PCTG"] = {
            "type": "PCTG",
            "filament_id": "QFA92",
            "filament_vendor": "3D Fuel",
            "nozzle_temperature": [240, 260],
        }
        self.original = dict(catalog)
        self.catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n")

    def tearDown(self):
        self.stub.stop()
        super().tearDown()

    def test_rename_swaps_key_keeping_content(self):
        result = self.run_cli("--apply", "--rename", "3D Fuel PCTG=3D-Fuel PCTG")
        self.assertEqual(result.returncode, 0, result.stderr)
        body = json.loads(self.catalog_path.read_text())
        self.assertNotIn("3D Fuel PCTG", body)
        self.assertEqual(body["3D-Fuel PCTG"], self.original["3D Fuel PCTG"])
        self.assertEqual(body["Generic PETG"], self.original["Generic PETG"])
        self.assertTrue((self.dir / "filament-0.4.json.pre-valvetag").exists())

    def test_rename_preview_without_apply(self):
        result = self.run_cli("--rename", "3D Fuel PCTG=3D-Fuel PCTG")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("3D Fuel PCTG", json.loads(self.catalog_path.read_text()))
        self.assertEqual(
            self.proposal()["renames"], [{"from": "3D Fuel PCTG", "to": "3D-Fuel PCTG"}]
        )

    def test_rename_refuses_missing_old_key(self):
        before = self.catalog_path.read_bytes()
        result = self.run_cli("--apply", "--rename", "Nope PCTG=X PCTG")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rename source", result.stderr + result.stdout)
        self.assertEqual(self.catalog_path.read_bytes(), before)

    def test_rename_refuses_existing_new_key(self):
        catalog = json.loads(self.catalog_path.read_text())
        catalog["3D-Fuel PCTG"] = {"type": "PCTG", "filament_id": "QFA99"}
        self.catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n")
        result = self.run_cli("--apply", "--rename", "3D Fuel PCTG=3D-Fuel PCTG")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("collides", result.stderr + result.stdout)


if __name__ == "__main__":
    unittest.main()
