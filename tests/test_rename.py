"""The move from the old name (ff_nfc) to lanetag_klipper:
the file helpers and each platform's migration, on a fake printer tree."""

import configparser
import importlib.util
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python"))

from lanetag import rename  # noqa: E402
from lanetag.klipper_plugin import merge_legacy_sections  # noqa: E402
from lanetag.platforms.klipper import migrate_files  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(path, text=""):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "w", encoding="utf-8") as f:
        f.write(text)
    return str(path)


def read(path):
    with open(str(path), encoding="utf-8") as f:
        return f.read()


# --- text helpers -----------------------------------------------------------


def test_rename_sections():
    text = (
        "[ff_nfc]\nreader: pn532\n[ff_nfc]  # mine\n#[ff_nfc]\n[ff_nfc_x]\n[gcode_macro ff_nfc]\n"
    )
    new, count = rename.rename_sections(text, "ff_nfc")
    assert count == 2
    assert new == (
        "[lanetag_klipper]\nreader: pn532\n[lanetag_klipper]  # mine\n#[ff_nfc]\n"
        "[ff_nfc_x]\n[gcode_macro ff_nfc]\n"
    )
    assert rename.rename_sections(new, "ff_nfc") == (new, 0)


def test_replace_include():
    text = "[include ff_nfc.cfg]\n#[include ff_nfc.cfg]\n[include other/ff_nfc.cfg]\n"
    new, count = rename.replace_include(text, "ff_nfc.cfg", "lanetag_klipper.cfg")
    assert count == 1
    assert new.splitlines()[0] == "[include lanetag_klipper.cfg]"
    assert new.splitlines()[1:] == text.splitlines()[1:]


def test_rewrite_file_backup(tmp_path):
    path = write(tmp_path / "user.cfg", "[ff_nfc]\nbeep: False\n")
    assert rename.rewrite_file(path, lambda t: rename.rename_sections(t, "ff_nfc"))
    assert read(path) == "[lanetag_klipper]\nbeep: False\n"
    assert read(path + rename.BACKUP_SUFFIX) == "[ff_nfc]\nbeep: False\n"
    assert not rename.rewrite_file(path, lambda t: rename.rename_sections(t, "ff_nfc"))
    assert not rename.rewrite_file(
        str(tmp_path / "missing.cfg"), lambda t: rename.rename_sections(t, "ff_nfc")
    )


def test_link_refuses_foreign(tmp_path):
    other = write(tmp_path / "other" / "x.py")
    mine = write(tmp_path / "clone" / "lanetag_klipper.py")
    path = str(tmp_path / "extras" / "lanetag_klipper.py")
    os.makedirs(os.path.dirname(path))
    os.symlink(other, path)
    try:
        rename.link(mine, path)
        raise AssertionError("replaced a working link elsewhere")
    except OSError:
        pass
    os.remove(path)
    os.symlink(str(tmp_path / "gone.py"), path)  # dead: replaced
    assert rename.link(mine, path) and os.readlink(path) == mine
    assert not rename.link(mine, path)


# --- klipper/ ---------------------------------------------------------------


def klipper_tree(
    tmp_path, entry="klipper", old="ff_nfc", cfg_old="ff_nfc.cfg", cfg_source="ff_nfc.cfg"
):
    clone = tmp_path / "lanetag-klipper"
    write(clone / "python" / "lanetag" / "__init__.py")
    write(clone / entry / "lanetag_klipper.py")
    write(clone / entry / (old + ".py"))
    write(clone / cfg_source)
    write(clone / (os.path.dirname(cfg_source) or ".") / "lanetag_klipper.cfg")
    klipper = tmp_path / "klipper"
    extras = klipper / "klippy" / "extras"
    os.makedirs(str(extras))
    os.makedirs(str(klipper / ".git" / "info"))
    os.symlink(str(clone / entry / (old + ".py")), str(extras / (old + ".py")))
    config = tmp_path / "printer_data" / "config"
    write(
        config / "printer.cfg",
        f"[include mainsail.cfg]\n[include {cfg_old}]\n\n[{old}]\nreader: pn532\n"
        "\n#*# <---------------------- SAVE_CONFIG ---------------------->\n",
    )
    os.symlink(str(clone / cfg_source), str(config / cfg_old))
    return clone, extras, config


def test_migrate_files_klipper(tmp_path):
    clone, extras, config = klipper_tree(tmp_path)
    result = migrate_files(
        str(clone),
        "klipper",
        [str(extras), None],
        str(config),
        "ff_nfc",
        "ff_nfc.cfg",
        "lanetag_klipper.cfg",
        "lanetag_klipper.cfg",
    )
    assert result["restart"]
    printer = read(config / "printer.cfg")
    assert "[include lanetag_klipper.cfg]\n\n[lanetag_klipper]\nreader: pn532\n" in printer
    assert os.readlink(str(config / "lanetag_klipper.cfg")) == str(clone / "lanetag_klipper.cfg")
    assert not os.path.lexists(str(config / "ff_nfc.cfg"))
    assert os.readlink(str(extras / "lanetag_klipper.py")) == str(
        clone / "klipper" / "lanetag_klipper.py"
    )
    assert not os.path.lexists(str(extras / "ff_nfc.py"))
    exclude = read(tmp_path / "klipper" / ".git" / "info" / "exclude")
    assert "klippy/extras/lanetag_klipper.py\n" in exclude
    assert (
        migrate_files(
            str(clone),
            "klipper",
            [str(extras)],
            str(config),
            "ff_nfc",
            "ff_nfc.cfg",
            "lanetag_klipper.cfg",
            "lanetag_klipper.cfg",
        )
        is None
    )


# --- settings in an old section -----------------------------------------------


class WrapperConfig:
    """Klipper's ConfigWrapper, as far as merge_legacy_sections uses it."""

    def __init__(self, fileconfig, section, accessed):
        self.fileconfig, self.section, self.accessed = fileconfig, section, accessed

    def get_name(self):
        return self.section

    def has_section(self, section):
        return self.fileconfig.has_section(section)

    def getsection(self, section):
        return WrapperConfig(self.fileconfig, section, self.accessed)

    def get_prefix_options(self, prefix):
        return [o for o in self.fileconfig.options(self.section) if o.startswith(prefix)]

    def get(self, option, default=None):
        self.accessed.add((self.section, option))
        if self.fileconfig.has_option(self.section, option):
            return self.fileconfig.get(self.section, option)
        return default


def test_merge_legacy_sections():
    fileconfig = configparser.RawConfigParser()
    fileconfig.read_string("[lanetag_klipper]\nbeep: True\n[ff_nfc]\nbeep: False\nreader: pn532\n")
    accessed = set()
    config = WrapperConfig(fileconfig, "lanetag_klipper", accessed)
    assert merge_legacy_sections(config) == ["reader"]
    assert config.get("reader") == "pn532" and config.get("beep") == "True"
    assert ("ff_nfc", "beep") in accessed and ("ff_nfc", "reader") in accessed


def load_entry(path):
    spec = importlib.util.spec_from_file_location(
        "entry_" + path.replace("/", "_")[:-3], os.path.join(REPO, path)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_legacy_entry_beside_new_section():
    fileconfig = configparser.RawConfigParser()
    fileconfig.read_string("[lanetag_klipper]\n[ff_nfc]\nreader: pn532\n")
    accessed = set()
    for path in ("klipper/ff_nfc.py",):
        obj = load_entry(path).load_config(WrapperConfig(fileconfig, "ff_nfc", accessed))
        assert not hasattr(obj, "get_status"), path  # not a Moonraker object
    assert ("ff_nfc", "reader") in accessed


def test_every_entry_has_its_platform():
    for path, platform in (
        ("klipper/lanetag_klipper.py", "klipper"),
        ("klipper/ff_nfc.py", "klipper"),
        ("qidi/lanetag_klipper.py", "qidi"),
    ):
        assert f'load_config(config, "{platform}")' in read(os.path.join(REPO, path)), path


def test_legacy_cfgs_keep_old_sections():
    # Old includes load these until the plugin moves the install.
    for path in ("lanetag_klipper.cfg", "qidi/qidi_user.cfg"):
        assert "\n[lanetag_klipper]\n" in read(os.path.join(REPO, path)), path


# --- the plugin's migration step -------------------------------------------------


class Stub:
    pass


def migrate_core(result=None, printing=False, error=None):
    from lanetag.klipper_plugin import LaneTagKlipper

    core = Stub()
    core.calls = []
    core.messages = []

    def migrate():
        core.calls.append("migrate")
        if error:
            raise error
        return result

    core.platform = Stub()
    core.platform.migrate_name = migrate
    core._printing = lambda: printing
    core.gcode = Stub()
    core.gcode.respond_info = core.messages.append
    core.reactor = Stub()
    core.reactor.NEVER = 9e99
    core.reactor.monotonic = lambda: 0.0
    core.reactor.register_callback = lambda cb, waketime=0.0: core.calls.append("restart")
    core._restart_moonraker = lambda: core.calls.append("moonraker")
    return core, lambda t=100.0: LaneTagKlipper._migrate_name(core, t)


def test_migrate_restarts_once():
    core, run = migrate_core({"restart": True, "moonraker": True, "notes": ["note"]})
    assert run() == core.reactor.NEVER
    assert core.calls == ["migrate", "moonraker", "restart"]
    assert core.migration == ["note"] and "NFC: note" in core.messages


def test_migrate_waits_while_printing_or_busy():
    core, run = migrate_core({"restart": True}, printing=True)
    assert run(100.0) == 160.0 and core.calls == []
    core, run = migrate_core({"retry": 10.0})
    assert run(100.0) == 110.0 and core.calls == ["migrate"]


def test_migrate_nothing_to_do_or_failed():
    core, run = migrate_core(None)
    assert run() == core.reactor.NEVER and core.calls == ["migrate"]
    core, run = migrate_core(error=OSError("read-only"))
    assert run() == core.reactor.NEVER and "read-only" in core.migration[0]
    assert "restart" not in core.calls


# --- the object's old name -------------------------------------------------------


def alias_core(name="lanetag_klipper", taken=None):
    from lanetag.klipper_plugin import LaneTagKlipper

    core = Stub()
    core.name = name
    core.objects = {} if taken is None else {"ff_nfc": taken}
    core.printer = Stub()
    core.printer.lookup_object = lambda n, default=None: core.objects.get(n, default)

    def add_object(n, obj):
        assert n not in core.objects, f"Printer object '{n}' already created"
        core.objects[n] = obj

    core.printer.add_object = add_object
    return core, lambda: LaneTagKlipper._add_old_object_name(core)


def test_object_also_answers_as_ff_nfc():
    core, run = alias_core()
    run()
    assert core.objects["ff_nfc"] is core


def test_old_name_left_to_an_ff_nfc_section():
    settings = object()
    core, run = alias_core(taken=settings)
    run()
    assert core.objects["ff_nfc"] is settings


def test_no_alias_while_running_under_the_old_name():
    core, run = alias_core(name="ff_nfc")
    run()
    assert core.objects == {}
