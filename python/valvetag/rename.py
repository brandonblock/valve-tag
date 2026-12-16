"""File helpers for the move from an old name (ff_nfc, lanetag_klipper) to
valvetag (names.py). The platforms' migrate_name uses them on the
printer's own config files; every helper does nothing when there is
nothing left to change, so a migration can run at every start.

Each changed file keeps its first version as <file>.before-valvetag."""

import logging
import os
import re
import shutil
import sys

from .names import LOGGER_NAME, NAME

LOGGER = logging.getLogger(LOGGER_NAME)
BACKUP_SUFFIX = ".before-" + NAME


def rename_sections(text, old, new=NAME):
    """Config section headers [old] become [new] (a comment after the
    header stays). Returns (text, count)."""
    pattern = re.compile(r"^(\s*)\[" + re.escape(old) + r"\](?=\s*(?:[#;].*)?$)", re.M)
    return pattern.subn(r"\1[" + new + "]", text)


def replace_include(text, old, new):
    """[include old] lines become [include new]. Returns (text, count)."""
    pattern = re.compile(r"^(\s*)\[include\s+" + re.escape(old) + r"\s*\]", re.M)
    return pattern.subn(lambda m: m.group(1) + "[include " + new + "]", text)


def rewrite_file(path, change):
    """Run change(text) -> (text, count) on the file; write it back when
    something changed, keeping the first version as a backup. Returns
    whether the file changed. A missing file is left alone."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return False
    new, count = change(text)
    if not count or new == text:
        return False
    backup = path + BACKUP_SUFFIX
    if not os.path.exists(backup):
        shutil.copy2(path, backup)
    tmp = path + "." + NAME + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new)
    shutil.copymode(path, tmp)
    os.replace(tmp, path)
    LOGGER.info("%s: %s updated for the new name (backup %s)", NAME, path, backup)
    return True


def link(target, path, folders=()):
    """Make path a symlink to target. A dead link, or one into target's own
    folder or one of folders (the plugin's old place), is replaced; a
    working link elsewhere or a real file is not (OSError). Returns whether
    the link changed. A missing target leaves path alone: linking would
    only create a dangling symlink (the tree no longer ships that file)."""
    if not os.path.exists(target):
        LOGGER.warning("%s: %s does not exist; leaving %s alone", NAME, target, path)
        return False
    if os.path.islink(path):
        current = os.readlink(path)
        if current == target:
            return False
        if os.path.exists(path):
            real = os.path.realpath(path)
            if real == os.path.realpath(target):
                return False
            mine = (os.path.dirname(os.path.realpath(target)),) + tuple(folders)
            if not _inside(real, mine):
                raise OSError(f"{path} links to {current}, not this plugin")
        os.remove(path)
    elif os.path.exists(path):
        raise OSError(f"{path} exists and is not a link")
    os.symlink(target, path)
    LOGGER.info("%s: linked %s -> %s", NAME, path, target)
    return True


def unlink_into(path, folders):
    """Remove the symlink path if it is dead or points into one of the
    folders. Returns whether it was removed."""
    if not os.path.islink(path):
        return False
    target = os.readlink(path)
    if not os.path.isabs(target):
        target = os.path.join(os.path.dirname(path), target)
    if not os.path.exists(path) or _inside(os.path.normpath(target), folders):
        os.remove(path)
        LOGGER.info("%s: removed the old link %s", NAME, path)
        return True
    return False


def _inside(path, folders):
    for folder in folders:
        folder = os.path.normpath(folder)
        if path == folder or path.startswith(folder.rstrip("/") + "/"):
            return True
    return False


def add_line(path, line):
    """Append line to a file (git's info/exclude) unless it is there.
    Returns whether it was added."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        if not os.path.isdir(os.path.dirname(path)):
            return False
        text = ""
    if line in text.splitlines():
        return False
    with open(path, "a", encoding="utf-8") as f:
        if text and not text.endswith("\n"):
            f.write("\n")
        f.write(line + "\n")
    return True


def running_extras_dir():
    """The klippy/extras folder of the Klipper that runs this, or None."""
    extras = sys.modules.get("extras")
    path = getattr(extras, "__path__", None)
    return list(path)[0] if path else None


def result(changed, notes=(), moonraker=False):
    """What a platform's migrate_name returns: None when nothing changed,
    else a Klipper restart (and Moonraker's when its config changed)."""
    if not changed:
        return {"notes": list(notes)} if notes else None
    return {"restart": True, "moonraker": moonraker, "notes": list(notes)}
