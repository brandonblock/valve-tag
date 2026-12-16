"""The qidi install scripts against a sandbox tree: install, re-run,
wipe + reconcile, uninstall, and the Valve Oil launcher resolution. The
scripts run with VALVETAG_SANDBOX=1, where root actions are logged instead
of executed."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

with open(REPO + "/qidi/common.sh") as _common:
    _save_mark = re.search(r'SAVE_MARK="([^"]+)"', _common.read())
assert _save_mark is not None, "SAVE_MARK missing from qidi/common.sh"
SAVE_MARK = _save_mark.group(1)

FACTORY_CFG = (
    """[respond]

[virtual_sdcard]
path: ~/printer_data/gcodes

[save_variables]
filename: ~/printer_data/config/saved_variables.cfg

"""
    + SAVE_MARK
    + """
#*# [bed_mesh] gone
"""
)

FACTORY_MOONRAKER = """[server]
host: 0.0.0.0

[machine]
"""

# Everything install.sh lays down as a link or rendered entry, wiped to
# simulate losing an install the way a firmware update or manual cleanup does.
INSTALLED_LINKS = (
    "printer_data/config/valvetag.cfg",
    "printer_data/config/qidi_user.cfg",
    "printer_data/config/valvetag.conf",
    "vo-klipper/klippy/extras/valvetag.py",
    "systemd/valvetag-qidi-reconcile.service",
)


class Sandbox:
    """A $HOME with a Qidi-shaped tree: both Klipper trees, printer_data,
    the Valve Oil choice file and a launcher that says valve_oil runs."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="ff_nfc_qidi_install_")
        for path in (
            "printer_data/config",
            "klipper/klippy/extras",
            "klipper/.git/info",
            "vo-klipper/klippy/extras",
            "vo-klipper/.git/info",
            "systemd",
            "bin",
        ):
            os.makedirs(self.dir + "/" + path)
        with open(self.dir + "/printer_data/config/printer.cfg", "w") as handle:
            handle.write(FACTORY_CFG)
        with open(self.dir + "/printer_data/config/moonraker.conf", "w") as handle:
            handle.write(FACTORY_MOONRAKER)
        with open(self.dir + "/printer_data/.vo_klipper.json", "w") as handle:
            handle.write('{"use": "valve_oil"}')
        with open(self.dir + "/bin/vo_klipper_launch.py", "w") as handle:
            handle.write(
                "#!/usr/bin/env python3\n"
                'import json\nprint(json.dumps({"would_run": "valve_oil"}))\n'
            )
        # A deterministic id: -nG reports VALVETAG_FAKE_GROUPS so the plugdev
        # branch of reconcile.sh is a property of the test, not of the host
        # user's real groups; every other call passes through.
        with open(self.dir + "/bin/id", "w") as handle:
            handle.write(
                "#!/bin/sh\n"
                'if [ "$1" = "-nG" ]; then\n'
                "    printf '%s\\n' \"${VALVETAG_FAKE_GROUPS:-dialout lpvideo}\"\n"
                "    exit 0\n"
                "fi\n"
                'exec /usr/bin/id "$@"\n'
            )
        os.chmod(self.dir + "/bin/id", 0o755)
        # Host-dependence tripwires: sandboxed scripts must never reach the
        # machine's real systemd or Moonraker. Any appearance in
        # host-calls.log is a bypass of the sandbox contract.
        with open(self.dir + "/bin/systemctl", "w") as handle:
            handle.write(
                '#!/bin/sh\nprintf \'systemctl %s\\n\' "$*" >> "$HOME/host-calls.log"\nexit 1\n'
            )
        with open(self.dir + "/bin/curl", "w") as handle:
            handle.write(
                '#!/bin/sh\nprintf \'curl %s\\n\' "$*" >> "$HOME/host-calls.log"\nexit 0\n'
            )
        os.chmod(self.dir + "/bin/systemctl", 0o755)
        os.chmod(self.dir + "/bin/curl", 0o755)

    def run(self, script, **extra):
        env = dict(
            os.environ,
            HOME=self.dir,
            REPO_DIR=REPO,
            PRINTER_DATA=self.dir + "/printer_data",
            UNIT_DIR=self.dir + "/systemd",
            VO_LAUNCHER=self.dir + "/bin/vo_klipper_launch.py",
            VO_KLIPPER_DIR=self.dir + "/vo-klipper",
            PATH=self.dir + "/bin:" + os.environ.get("PATH", ""),
            VALVETAG_SANDBOX="1",
            VALVETAG_ACTION_LOG=self.dir + "/actions.log",
        )
        env.pop("KLIPPER_DIR", None)
        env.update(extra)
        return subprocess.run(
            ["bash", REPO + "/qidi/" + script], env=env, capture_output=True, text=True
        )

    def read(self, path):
        with open(self.dir + "/" + path) as handle:
            return handle.read()

    def wipe(self, *links):
        for link in links or INSTALLED_LINKS:
            os.remove(self.dir + "/" + link)

    def run_watch(self, **extra):
        env = dict(
            os.environ,
            HOME=self.dir,
            REPO_DIR=REPO,
            PRINTER_DATA=self.dir + "/printer_data",
            UNIT_DIR=self.dir + "/systemd",
            VO_LAUNCHER=self.dir + "/bin/vo_klipper_launch.py",
            VO_KLIPPER_DIR=self.dir + "/vo-klipper",
            PATH=self.dir + "/bin:" + os.environ.get("PATH", ""),
            VALVETAG_SANDBOX="1",
            VALVETAG_ACTION_LOG=self.dir + "/actions.log",
        )
        env.pop("KLIPPER_DIR", None)
        env.update(extra)
        return subprocess.run(
            ["bash", REPO + "/qidi/update-watch.sh"], env=env, capture_output=True, text=True
        )


class QidiInstallTest(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox()
        self.addCleanup(shutil.rmtree, self.box.dir, True)

    def test_install(self):
        done = self.box.run("install.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        extras = self.box.dir + "/vo-klipper/klippy/extras/valvetag.py"
        self.assertTrue(os.path.islink(extras))
        self.assertEqual(os.path.realpath(extras), REPO + "/qidi/valvetag.py")
        self.assertTrue(os.path.islink(self.box.dir + "/printer_data/config/qidi_user.cfg"))
        cfg = self.box.read("printer_data/config/printer.cfg")
        self.assertIn("[include valvetag.cfg]", cfg)
        self.assertIn("[include qidi_user.cfg]", cfg)
        self.assertLess(cfg.index("[include valvetag.cfg]"), cfg.index("SAVE_CONFIG"))
        self.assertLess(cfg.index("[include qidi_user.cfg]"), cfg.index("SAVE_CONFIG"))
        unit = self.box.read("systemd/valvetag-qidi-reconcile.service")
        self.assertIn('Environment="KLIPPER_DIR=' + self.box.dir + '/vo-klipper"', unit)
        self.assertIn("ExecStart=" + REPO + "/qidi/reconcile.sh", unit)
        watch_path = self.box.read("systemd/valvetag-vo-update-watch.path")
        self.assertIn("PathChanged=" + self.box.dir + "/vo-klipper", watch_path)
        self.assertIn("PathChanged=" + self.box.dir + "/vo-klipper/klippy", watch_path)
        watch_service = self.box.read("systemd/valvetag-vo-update-watch.service")
        self.assertIn("ExecStart=" + REPO + "/qidi/update-watch.sh", watch_service)
        actions = self.box.read("actions.log")
        self.assertIn("systemctl enable --now valvetag-vo-update-watch.path", actions)
        self.assertIn("install -m 644 " + REPO + "/qidi/99-valvetag.rules", actions)
        self.assertIn("usermod -aG plugdev", actions)
        self.assertIn("systemctl enable valvetag-qidi-reconcile.service", actions)

    def test_update_watch_restores_a_wiped_link(self):
        # The VO-updater wipe: the tree swap removes the extras link. The
        # watch script must re-run the reconcile and put it back within
        # seconds of the wipe, not at next boot.
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        link = self.box.dir + "/vo-klipper/klippy/extras/valvetag.py"
        os.remove(link)
        self.assertFalse(os.path.exists(link))
        done = self.box.run_watch()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.path.realpath(link), REPO + "/qidi/valvetag.py")
        self.assertIn("Module link missing or stale", done.stdout)

    def test_watch_units_survive_an_update_storm(self):
        # A real VO update churns the tree for a sustained window and every
        # exit of the oneshot re-checks the paths instantly. The trigger
        # limit must drop excess fires instead of letting the start rate
        # limit fail the .path unit (systemd propagates that failure to
        # path units and ends the watch until next boot), the oneshot
        # debounces, and the watched set includes klippy/extras: inotify is
        # not recursive, so an extras-only wipe changes nothing above it.
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        path = self.box.read("systemd/valvetag-vo-update-watch.path")
        self.assertIn("PathChanged=" + self.box.dir + "/vo-klipper/klippy/extras", path)
        self.assertIn("TriggerLimitIntervalSec=10s", path)
        self.assertIn("TriggerLimitBurst=30", path)
        service = self.box.read("systemd/valvetag-vo-update-watch.service")
        self.assertIn("ExecStartPre=/bin/sleep 3", service)
        self.assertNotIn("StartLimitBurst=9", service)
        self.assertNotIn("StartLimitIntervalSec=120", service)

    def test_update_watch_restarts_halted_klippy_when_idle(self):
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        link = self.box.dir + "/vo-klipper/klippy/extras/valvetag.py"
        os.remove(link)
        done = self.box.run_watch(VALVETAG_FAKE_KLIPPY_HALTED="1", VALVETAG_FAKE_PRINT_STATE="idle")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.islink(link))
        self.assertIn("systemctl restart klipper.service", self.box.read("actions.log"))

    def test_update_watch_never_restarts_a_live_print(self):
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        link = self.box.dir + "/vo-klipper/klippy/extras/valvetag.py"
        os.remove(link)
        done = self.box.run_watch(
            VALVETAG_FAKE_KLIPPY_HALTED="1", VALVETAG_FAKE_PRINT_STATE="printing"
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("a print is live", done.stdout)
        self.assertNotIn("systemctl restart klipper.service", self.box.read("actions.log"))

    def test_update_watch_blocks_restart_on_unknown_state(self):
        # Moonraker unreachable mid-update: no state, no restart. The guard
        # fails closed - a live print with a dead Moonraker stays alive.
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        os.remove(self.box.dir + "/vo-klipper/klippy/extras/valvetag.py")
        done = self.box.run_watch(VALVETAG_FAKE_KLIPPY_HALTED="1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("systemctl restart klipper.service", self.box.read("actions.log"))

    def test_update_watch_tolerates_a_disassembled_tree(self):
        # Mid-swap the updater has the tree half-removed; dying there would
        # fast-fail into the start rate limit and end the watch. Exit 0 and
        # wait: the path unit re-fires when the tree reappears.
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        link = self.box.dir + "/vo-klipper/klippy/extras/valvetag.py"
        os.remove(link)
        os.rename(self.box.dir + "/vo-klipper", self.box.dir + "/vo-klipper.away")
        done = self.box.run_watch()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("waiting for the tree", done.stdout)
        os.rename(self.box.dir + "/vo-klipper.away", self.box.dir + "/vo-klipper")
        done = self.box.run_watch()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.path.realpath(link), REPO + "/qidi/valvetag.py")

    def test_sandboxed_scripts_never_leave_the_machine(self):
        # The sandbox contract: no host systemd, no host Moonraker. The
        # bin/ stubs record any bypass in host-calls.log.
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        os.remove(self.box.dir + "/vo-klipper/klippy/extras/valvetag.py")
        done = self.box.run_watch()
        self.assertEqual(done.returncode, 0, done.stderr)
        if os.path.exists(self.box.dir + "/host-calls.log"):
            self.fail(
                "sandboxed scripts reached host systemd/Moonraker: "
                + self.box.read("host-calls.log")
            )

    def test_uninstall_stops_the_watch_service(self):
        # An in-flight watch oneshot would re-create what uninstall removes.
        self.box.run("install.sh")
        done = self.box.run("uninstall.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(
            "systemctl stop valvetag-vo-update-watch.service", self.box.read("actions.log")
        )

    def test_user_already_in_plugdev_skips_usermod(self):
        box = Sandbox()
        self.addCleanup(shutil.rmtree, box.dir, True)
        done = box.run("install.sh", VALVETAG_FAKE_GROUPS="plugdev dialout")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("usermod -aG plugdev", box.read("actions.log"))

    def test_update_manager_entry_is_registered_but_disabled(self):
        done = self.box.run("install.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        conf = self.box.read("printer_data/config/valvetag.conf")
        self.assertIn("path: " + REPO, conf)
        origin = (
            subprocess.run(
                ["git", "-C", REPO, "remote", "get-url", "origin"],
                capture_output=True,
                text=True,
            ).stdout.strip()
            or "file://" + REPO
        )
        self.assertIn("origin: " + origin, conf)
        self.assertIn("managed_services: klipper", conf)
        self.assertIn("is_enabled: false", conf)
        mconf = self.box.read("printer_data/config/moonraker.conf")
        self.assertIn("[include valvetag.conf]", mconf)

    def test_rerun_keeps_moonraker_include_single(self):
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        first = self.box.read("printer_data/config/moonraker.conf")
        again = self.box.run("install.sh")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.box.read("printer_data/config/moonraker.conf"), first)

    def test_wipe_reconcile_restores_the_update_entry(self):
        self.box.run("install.sh")
        with open(self.box.dir + "/printer_data/config/moonraker.conf", "w") as handle:
            handle.write(FACTORY_MOONRAKER)
        self.box.wipe()
        done = self.box.run("reconcile.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        mconf = self.box.read("printer_data/config/moonraker.conf")
        self.assertIn("[include valvetag.conf]", mconf)
        conf = self.box.read("printer_data/config/valvetag.conf")
        self.assertIn("is_enabled: false", conf)
        self.assertTrue(os.path.islink(self.box.dir + "/printer_data/config/qidi_user.cfg"))

    def test_uninstall_removes_the_update_entry(self):
        self.box.run("install.sh")
        done = self.box.run("uninstall.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        mconf = self.box.read("printer_data/config/moonraker.conf")
        self.assertNotIn("[include valvetag.conf]", mconf)
        self.assertFalse(os.path.exists(self.box.dir + "/printer_data/config/valvetag.conf"))
        actions = self.box.read("actions.log")
        self.assertIn("systemctl disable --now valvetag-qidi-reconcile.service", actions)
        self.assertIn("rm -f /etc/udev/rules.d/99-valvetag.rules", actions)

    def test_rerun_is_idempotent(self):
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        first = self.box.read("printer_data/config/printer.cfg")
        again = self.box.run("install.sh")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.box.read("printer_data/config/printer.cfg"), first)

    def test_wipe_then_reconcile_restores(self):
        self.box.run("install.sh")
        with open(self.box.dir + "/printer_data/config/printer.cfg", "w") as handle:
            handle.write(FACTORY_CFG)  # a firmware update restores its own printer.cfg
        self.box.wipe(
            "printer_data/config/valvetag.cfg",
            "printer_data/config/qidi_user.cfg",
            "vo-klipper/klippy/extras/valvetag.py",
            "systemd/valvetag-qidi-reconcile.service",
        )
        done = self.box.run("reconcile.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.islink(self.box.dir + "/vo-klipper/klippy/extras/valvetag.py"))
        cfg = self.box.read("printer_data/config/printer.cfg")
        self.assertIn("[include valvetag.cfg]", cfg)
        self.assertIn("[include qidi_user.cfg]", cfg)
        self.assertTrue(os.path.isfile(self.box.dir + "/systemd/valvetag-qidi-reconcile.service"))

    def test_uninstall(self):
        self.box.run("install.sh")
        # The git-exclude entry reconcile adds goes on uninstall too.
        exclude = self.box.dir + "/vo-klipper/.git/info/exclude"
        with open(exclude) as handle:
            self.assertIn("klippy/extras/valvetag.py", handle.read())
        done = self.box.run("uninstall.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(self.box.dir + "/vo-klipper/klippy/extras/valvetag.py"))
        self.assertFalse(os.path.islink(self.box.dir + "/printer_data/config/valvetag.cfg"))
        self.assertFalse(os.path.islink(self.box.dir + "/printer_data/config/qidi_user.cfg"))
        cfg = self.box.read("printer_data/config/printer.cfg")
        self.assertNotIn("[include valvetag.cfg]", cfg)
        self.assertNotIn("[include qidi_user.cfg]", cfg)
        with open(exclude) as handle:
            self.assertNotIn("klippy/extras/valvetag.py", handle.read())
        self.assertFalse(os.path.exists(self.box.dir + "/systemd/valvetag-qidi-reconcile.service"))
        actions = self.box.read("actions.log")
        self.assertIn("systemctl disable --now valvetag-qidi-reconcile.service", actions)
        self.assertIn("rm -f /etc/udev/rules.d/99-valvetag.rules", actions)

    def test_tree_without_the_launcher_falls_back(self):
        done = self.box.run("install.sh", VO_LAUNCHER="/nonexistent/launcher.py")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.islink(self.box.dir + "/klipper/klippy/extras/valvetag.py"))

    def test_klipper_dir_override_wins(self):
        done = self.box.run("install.sh", KLIPPER_DIR=self.box.dir + "/klipper")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.islink(self.box.dir + "/klipper/klippy/extras/valvetag.py"))
        unit = self.box.read("systemd/valvetag-qidi-reconcile.service")
        self.assertIn('Environment="KLIPPER_DIR=' + self.box.dir + '/klipper"', unit)

    def test_reconcile_adopts_an_older_install(self):
        # An ff_nfc- or lanetag_klipper-era install's links, include lines,
        # rendered Moonraker entry, unit and udev rule are replaced, not
        # duplicated: the same boot-time reconcile that heals firmware
        # updates also moves older installs over.
        self.assertEqual(self.box.run("install.sh").returncode, 0)
        root = self.box.dir
        # Links from an older install (dangling: the old clone is gone).
        os.symlink("/gone/ffnfc.py", root + "/vo-klipper/klippy/extras/ff_nfc.py")
        os.symlink(
            "/gone/lanetag_klipper.py", root + "/vo-klipper/klippy/extras/lanetag_klipper.py"
        )
        os.symlink("/gone/ff_nfc.cfg", root + "/printer_data/config/ff_nfc.cfg")
        os.symlink("/gone/lanetag_klipper.cfg", root + "/printer_data/config/lanetag_klipper.cfg")
        # The lanetag era's include lines and rendered Moonraker entry.
        with open(root + "/printer_data/config/printer.cfg", "w") as handle:
            handle.write(FACTORY_CFG + "[include lanetag_klipper.cfg]\n[include ff_nfc.cfg]\n")
        with open(root + "/printer_data/config/moonraker.conf", "w") as handle:
            handle.write(FACTORY_MOONRAKER + "[include lanetag-klipper.conf]\n")
        with open(root + "/printer_data/config/lanetag-klipper.conf", "w") as handle:
            handle.write(
                "[update_manager lanetag-klipper]\norigin: https://old.example/lanetag-klipper.git\n"
            )
        with open(root + "/systemd/lanetag-qidi-reconcile.service", "w") as handle:
            handle.write("[Unit]\nDescription=old\n")
        done = self.box.run("reconcile.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.lexists(root + "/vo-klipper/klippy/extras/ff_nfc.py"))
        self.assertFalse(os.path.lexists(root + "/vo-klipper/klippy/extras/lanetag_klipper.py"))
        self.assertFalse(os.path.lexists(root + "/printer_data/config/ff_nfc.cfg"))
        self.assertFalse(os.path.lexists(root + "/printer_data/config/lanetag_klipper.cfg"))
        cfg = self.box.read("printer_data/config/printer.cfg")
        self.assertIn("[include valvetag.cfg]", cfg)
        self.assertNotIn("[include lanetag_klipper.cfg]", cfg)
        self.assertNotIn("[include ff_nfc.cfg]", cfg)
        mconf = self.box.read("printer_data/config/moonraker.conf")
        self.assertIn("[include valvetag.conf]", mconf)
        self.assertNotIn("[include lanetag-klipper.conf]", mconf)
        self.assertFalse(os.path.exists(root + "/printer_data/config/lanetag-klipper.conf"))
        actions = self.box.read("actions.log")
        # Root actions are logged in the sandbox, not executed: the old
        # unit's disable and removal show in the log.
        self.assertIn("systemctl disable --now lanetag-qidi-reconcile.service", actions)
        self.assertIn("rm -f " + root + "/systemd/lanetag-qidi-reconcile.service", actions)
        self.assertIn("rm -f /etc/udev/rules.d/99-lanetag-klipper.rules", actions)


if __name__ == "__main__":
    unittest.main()
