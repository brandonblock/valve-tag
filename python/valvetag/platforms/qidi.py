"""Qidi printers on Valve Oil (Max 3, Max 4, Plus4, ...): the klipper
platform (one toolhead) whose on-printer spool is the external spool
(slot 16).

A scan writes slot 16's filament ID and color (SAVE_VARIABLE
filament_slot16 / color_slot16), which the stock touchscreen's Load flow
follows, and binds the Spoolman spool: through Valve Oil's vo_spoolman
(VO_SPOOLMAN_SLOT) when the printer has it, else Moonraker's active
spool. The QIDI filament ID comes from the spool's qidi_filament_id extra
field in Spoolman, else from QIDI's filament catalog (the entry for the
spool's vendor and material, else the catalog's Generic entry for the
material); when nothing matches, the scan warns and slot 16 keeps its
filament.

USB readers: like the klipper platform, the reader search never probes a
Klipper MCU."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from ..names import LOGGER_NAME
from ..spoolman import is_bound
from ..tag import normalize_color
from .klipper import KlipperPlatform

if TYPE_CHECKING:
    from ..klipper_plugin import Scan

# The [valvetag] options only this platform reads.
OPTIONS = ("filament_db",)
SLOT = 16
# QIDI's catalog of loadable filaments: display name -> entry with type,
# filament_id and filament_vendor ("QIDI" | "Generic").
FILAMENT_DB = "/home/qidi/QIDI_Client/resource/filament_config/filament-0.4.json"

LOGGER = logging.getLogger(LOGGER_NAME)


def generic_materials(material):
    """Catalog materials to try for a decorated one, longest first
    ("PLA SILK" -> PLA SILK, PLA)."""
    words = [w for w in re.split(r"[\s+]+", (material or "").upper()) if w]
    while words:
        yield " ".join(words)
        words = words[:-1]


def clean_id(value) -> str | None:
    """A filament ID safe to wrap once in quotes for SAVE_VARIABLE.

    Spool extra fields and hand-edited library entries sometimes carry
    their own quoting ('"QFT02"' was on a fleet spool), and a doubly
    quoted VALUE is unparsable for Valve Oil's fast save - which takes
    klippy down on this build (2026-12-17). Strip the wrapping; refuse
    ids that still contain quote or backslash characters."""
    text = str(value or "").strip().strip("\"'").strip()
    if not text or any(ch in text for ch in "\"'\\"):
        return None
    return text


class QidiPlatform(KlipperPlatform):
    name = "qidi"
    # This platform's installs are linked to qidi/valvetag.py, not
    # the generic entry the base migrate_name would relink to.
    migrate_entry = "qidi"

    def __init__(self, core, config):
        KlipperPlatform.__init__(self, core, config)
        self.sensor_name = config.get("filament_sensor", "filament_switch_sensor")
        self.filament_db = config.get("filament_db", FILAMENT_DB)
        self._catalog = None
        self._catalog_mtime = None
        self.filament_id = None  # last ID written to slot 16
        self._restore_probe = 0
        self._restore_spent = False
        self._last_empty = None  # reactor time the sensor last read empty, printing only

    def catalog(self):
        """QIDI's filament catalog, {} when it cannot be read. Re-read
        when the file changes, so a material added on VO's Filaments page
        lands without a restart."""
        try:
            mtime = os.stat(self.filament_db).st_mtime_ns
        except OSError:
            mtime = None
        if self._catalog is None or self._catalog_mtime != mtime:
            try:
                with open(self.filament_db) as handle:
                    self._catalog = json.load(handle)
            except (OSError, ValueError) as exc:
                LOGGER.warning("valvetag: filament catalog %s: %s", self.filament_db, exc)
                self._catalog = {}
            self._catalog_mtime = mtime
        return self._catalog

    def qidi_id(self, scan):
        """The QIDI filament ID for a scan, or None: the spool's
        qidi_filament_id extra field, else the catalog entry for the
        spool's vendor and material, else the Generic entry for the
        material."""
        spool = scan.spool or {}
        extra = clean_id((spool.get("extra") or {}).get("qidi_filament_id"))
        if extra:
            return extra
        catalog = self.catalog()
        vendor = ((spool.get("filament") or {}).get("vendor") or {}).get("name") or ""
        vendor = vendor.upper()
        material = (scan.material() or "").upper()
        for entry in catalog.values():
            if (
                vendor
                and entry.get("type", "").upper() == material
                and entry.get("filament_vendor", "").upper() == vendor
            ):
                return clean_id(entry.get("filament_id"))
        for candidate in generic_materials(material):
            for entry in catalog.values():
                if (
                    entry.get("type", "").upper() == candidate
                    and (entry.get("filament_vendor") or "").upper() == "GENERIC"
                ):
                    return clean_id(entry.get("filament_id"))
        return None

    def vo_spoolman(self):
        return self.printer.lookup_object("vo_spoolman", None) is not None

    def note_filament(self) -> None:
        """Worker-thread cadence: record when the toolhead sensor reads
        empty during a print or pause. That is the evidence a mid-print
        tap needs to rebind - an unload or runout must pull the filament
        past the sensor - and idle empties are just an unloaded printer."""
        if self.sensor is None:
            return
        stats = self.printer.lookup_object("print_stats", None)
        state = (stats.get_status(0.0).get("state") if stats is not None else "") or ""
        if state in ("printing", "paused") and not self._loaded():
            self._last_empty = time.monotonic()

    def swap_since_bind(self, assigned_at: float | None) -> bool:
        """The toolhead sensor saw filament leave since the binding was
        made, or it is empty right now (a tap taken mid-swap). Evidence
        from before the bind is what loaded the bound spool and does not
        count."""
        if self.sensor is None or not self._loaded():
            return True
        return self._last_empty is not None and (
            assigned_at is None or self._last_empty >= assigned_at
        )

    def _save_variables(self) -> dict[str, Any]:
        return (
            getattr(self.printer.lookup_object("save_variables", None), "allVariables", None) or {}
        )

    def state_event(self, assigned: bool) -> str | None:
        """Also flag an out-of-band preset edit: the saved slot 16 catalog ID
        moved to something this plugin did not write (the QIDI UI's own
        filament change), so the bound spool no longer matches. A scan that
        resolved no QIDI ID wrote no preset, so it judges nothing."""
        event = KlipperPlatform.state_event(self, assigned)
        if event or not assigned:
            return event
        variables = self._save_variables()
        saved = variables.get("filament_slot16")
        if saved is None or self.filament_id is None:
            return None
        return "edited" if str(saved).strip("'\"") != self.filament_id else None

    def restore_assignment(self) -> tuple[bool, str | None]:
        """Arm the unload auto-clear across a restart: VO's slot 16 binding
        survives one in save_variables (and keeps attributing usage), while
        the plugin's assignment flag does not. Returns (True, None) once
        armed, (False, None) when there is no persisted binding (or VO's
        Box path owns the slots), and (True, "unloaded") when the binding
        is in force but the sensor read empty on two consecutive checks:
        the unload happened while klippy was down. Without a sensor, never
        arm; one empty boot sample alone stays pending until the next. The
        unload fires once per load: a save on VO's side that lags (or
        fails) cannot re-fire the clear every poll."""
        if not self.vo_spoolman() or self.sensor is None:
            return (False, None)
        variables = self._save_variables()
        if variables.get("enable_box") == 1:
            return (False, None)
        if not (variables.get("vo_spoolman_spools") or {}).get("slot16"):
            self._restore_probe = 0
            return (False, None)
        if self._loaded():
            self._restore_probe = 0
            self._restore_spent = False
            return (True, None)
        if self._restore_spent:
            return (False, None)
        self._restore_probe += 1
        if self._restore_probe < 2:
            return (False, None)
        self._restore_spent = True
        return (True, "unloaded")

    def clear_assignment(
        self,
        label: str,
        respond: Callable[[str], Any],
        run_gcode: Callable[[str], Any],
    ) -> None:
        if self.vo_spoolman():
            run_gcode(f"VO_SPOOLMAN_SLOT SLOT={SLOT} SPOOL=0")
            # VO's sync goes dormant when its last binding clears and leaves
            # the previously active spool in place; null it so nothing books
            # usage against it.
            self.core._set_active_spool(None)
            respond(f"NFC: {label} de-registered; slot {SLOT} has no spool")
            return
        KlipperPlatform.clear_assignment(self, label, respond, run_gcode)

    def slot_label(self, slots, n):
        return "The external spool"

    def slot_word(self, slots):
        return "external spool"

    def status_lines(self) -> list[str]:
        lines = KlipperPlatform.status_lines(self)
        if self.filament_id is not None:
            lines.append(f"External spool (slot {SLOT}): QIDI {self.filament_id}")
        return lines

    def assign(
        self,
        scan: Scan,
        slot_number: int,
        slots: dict[str, Any],
        label: str,
        respond: Callable[[str], Any],
        run_gcode: Callable[[str], Any],
    ) -> None:
        core = self.core
        spool = scan.spool
        material = scan.material() or ""
        color = normalize_color(scan.color()) or ""
        self.current = {"material": material, "color": color}
        self._restore_probe = 0
        self._restore_spent = False
        core._write_lane_data(1, core._lane_info(scan, material or None, color or None))
        self.filament_id = self.qidi_id(scan)
        if self.filament_id is None:
            respond(f"NFC: no QIDI filament ID for {scan.title()}; slot {SLOT} keeps its filament")
        else:
            run_gcode(f"SAVE_VARIABLE VARIABLE=filament_slot16 VALUE='\"{self.filament_id}\"'")
            if color:
                run_gcode(f"SAVE_VARIABLE VARIABLE=color_slot16 VALUE=\"['{color}']\"")
        if spool is not None:
            if self.vo_spoolman():
                run_gcode(f"VO_SPOOLMAN_SLOT SLOT={SLOT} SPOOL={int(spool['id'])}")
            else:
                core._set_active_spool(spool["id"])
            if (
                core.bind_card_uid
                and scan.uid
                and core.spoolman is not None
                and not is_bound(spool, scan.uid)
            ):
                core._in_background(core.spoolman.bind_uid, spool, scan.uid, scan.tag_format)
            respond(f"NFC: {label} now has {scan.title()} (Spoolman spool {int(spool['id'])})")
            return
        if self.vo_spoolman():
            run_gcode(f"VO_SPOOLMAN_SLOT SLOT={SLOT} SPOOL=0")
            respond(
                f"NFC: {label} now has {scan.title()}; not in Spoolman, so slot {SLOT} has no spool"
            )
        elif self.clear_active_spool:
            core._set_active_spool(None)
            text = (
                " ".join(p for p in (material, "#" + color if color else "") if p) or scan.title()
            )
            respond(f"NFC: {label} now has {text}; not in Spoolman, so no spool is active")
        else:
            respond(f"NFC: {label} now has {scan.title()} (not in Spoolman)")
