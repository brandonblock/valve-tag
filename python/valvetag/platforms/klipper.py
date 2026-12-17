"""Any Klipper printer with Moonraker (Sovol, Voron, RatRig, ...): one
toolhead, or AFC lanes when the AFC-Klipper-Add-On runs.

One toolhead: a scanned spool is the spool on the printer, so there is no
slot prompt. The tag's Spoolman spool becomes Moonraker's active spool
(Spoolman tracks its usage), the tag's UID is linked to the spool in
Spoolman, and lane_data slot 1 gets its material and color for slicers and
screens that read it. A tag with no Spoolman spool clears the active spool
(option clear_active_spool), so usage isn't booked on the spool that was
loaded before.

With AFC, the slots are AFC's lanes in AFC's order: a scan asks which lane
(or goes to the lane the filament is inserted into), and a Spoolman spool
goes to that lane with SET_SPOOL_ID. AFC then keeps the lane's spool, makes
it the active spool when the lane loads and writes lane_data. A tag without
a spool sets the lane's material and color (SET_MATERIAL, SET_COLOR).

USB readers: the reader search never probes a Klipper MCU (USB ID
1d50:614e) or a port named by an [mcu] serial: option, and only probes the
USB serial chips readers use (readers/detect.py)."""

from __future__ import annotations

import glob
import logging
import os
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .. import rename
from ..lane_data import LaneData
from ..names import NAME
from ..spoolman import is_bound
from ..tag import normalize_color

if TYPE_CHECKING:
    from ..klipper_plugin import Scan

# Seconds after SET_SPOOL_ID before the AFC lane is checked for the spool
# (AFC fetches it from Spoolman after the command returns).
AFC_CHECK_DELAY = 5.0
# The [valvetag] options only this platform reads.
OPTIONS = ("filament_sensor", "clear_active_spool")

LOGGER = logging.getLogger(__name__)


def migrate_files(
    plugin_dir, entry, extras_dirs, config_dir, old, cfg_old=None, cfg_new=None, cfg_source=None
):
    """Moves an install made by klipper/install.sh from the old names: the
    module link in each extras folder (<entry>/valvetag.py in place
    of <old>.py), the config link cfg_old -> cfg_new (to cfg_source in the
    clone), [include cfg_old] and [old] in the config folder's .cfg files.
    The new links come first: a failure there leaves the config alone.
    Returns rename.result."""
    changed = []
    module = os.path.join(plugin_dir, entry, NAME + ".py")
    extras_dirs = [
        d for d in dict.fromkeys(os.path.realpath(d) for d in extras_dirs if d) if os.path.isdir(d)
    ]
    for extras in extras_dirs:
        if rename.link(module, os.path.join(extras, NAME + ".py")):
            changed.append(os.path.join(extras, NAME + ".py"))
        klipper = os.path.dirname(os.path.dirname(extras))
        if os.path.isdir(os.path.join(klipper, ".git", "info")):
            # Keeps Moonraker from calling Klipper's checkout dirty.
            rename.add_line(
                os.path.join(klipper, ".git", "info", "exclude"), f"klippy/extras/{NAME}.py"
            )
    old_link = os.path.join(config_dir, cfg_old) if cfg_old else None
    if (
        old_link
        and os.path.islink(old_link)
        and cfg_source
        and cfg_new
        and rename.link(
            os.path.join(plugin_dir, cfg_source), os.path.join(config_dir, cfg_new), (plugin_dir,)
        )
    ):
        changed.append(cfg_new)

    def change(text):
        count = 0
        if cfg_old:
            text, n = rename.replace_include(text, cfg_old, cfg_new)
            count += n
        text, n = rename.rename_sections(text, old)
        return text, count + n

    for path in sorted(glob.glob(os.path.join(config_dir, "*.cfg"))):
        if not os.path.islink(path) and rename.rewrite_file(path, change):
            changed.append(path)
    if old_link and rename.unlink_into(old_link, (plugin_dir,)):
        changed.append(old_link)
    for extras in extras_dirs:
        if rename.unlink_into(os.path.join(extras, old + ".py"), (plugin_dir,)):
            changed.append(os.path.join(extras, old + ".py"))
    return rename.result(changed)


def afc_material(material):
    """MATERIAL= for AFC's SET_MATERIAL: one word (PLA SILK -> PLA-SILK)."""
    text = re.sub(r"[^A-Za-z0-9+_.-]+", "-", str(material or "").strip()).strip("-")
    return text[:32] or None


def slot_text(scan: Scan, material: str | None, color: str | None) -> str:
    """The slot's material/color summary for a respond line, or the scan's
    title."""
    return " ".join(p for p in (material, "#" + color if color else "") if p) or scan.title()


class KlipperPlatform:
    name = "klipper"
    lane_data_class = LaneData

    def __init__(self, core, config):
        self.core = core
        self.printer = core.printer
        self.sensor_name = config.get("filament_sensor", "filament_sensor")
        self.clear_active_spool = config.getboolean("clear_active_spool", True)
        self.sensor = None
        self.current = {"material": "", "color": ""}
        self._presence = None
        self._checks = []  # (lane name, spool ID, label) given to AFC
        self._check_timer = None

    def connect(self):
        pass

    def disconnect(self):
        if self._check_timer is not None:
            self.core.reactor.unregister_timer(self._check_timer)
            self._check_timer = None
        self._checks = []

    def ready(self):
        self.sensor = self.printer.lookup_object(f"filament_switch_sensor {self.sensor_name}", None)

    def _bind_spool(self, scan: Scan, spool: dict[str, Any]) -> None:
        """Links the tag's UID to the Spoolman spool (option bind_card_uid)."""
        core = self.core
        if (
            core.bind_card_uid
            and scan.uid
            and core.spoolman is not None
            and not is_bound(spool, scan.uid)
        ):
            core._in_background(core.spoolman.bind_uid, spool, scan.uid, scan.tag_format)

    # --- AFC ---------------------------------------------------------------

    def afc(self):
        return self.printer.lookup_object("AFC", None)

    def afc_lanes(self):
        """AFC's lanes in AFC's order, or [] without AFC."""
        lanes = getattr(self.afc(), "lanes", None)
        return list(lanes.values()) if isinstance(lanes, dict) else []

    def afc_lane(self, slot_number):
        lanes = self.afc_lanes()
        return lanes[slot_number - 1] if 0 < slot_number <= len(lanes) else None

    def lane_slot(self, lane):
        """The slot of an AFC lane name (NFC_ASSIGN LANE=), or None."""
        for n, found in enumerate(self.afc_lanes(), 1):
            if getattr(found, "name", None) == lane:
                return n
        return None

    def _afc_slots(self, lanes: list[Any]) -> dict[str, Any]:
        function = getattr(self.afc(), "function", None)
        try:
            current = function.get_current_lane() if function is not None else None
        except Exception:
            current = None
        info = {
            "current": 0,
            "presence": True,
            "slots": {},
        }
        for n, lane in enumerate(lanes, 1):
            if lane.name == current:
                info["current"] = n
            info["slots"][n] = {
                "material": str(getattr(lane, "material", "") or ""),
                "color": str(getattr(lane, "color", "") or "").replace("#", "").upper()[:6],
                # A spool is in the lane (AFC's prep sensor).
                "loaded": bool(getattr(lane, "prep_state", False)),
            }
        return info

    def _check_later(self, lane_name, spool_id, label):
        """AFC fetches a spool from Spoolman after SET_SPOOL_ID returns and
        may refuse it then; say so if the lane does not have it
        AFC_CHECK_DELAY seconds later."""
        reactor = self.core.reactor
        self._checks.append((lane_name, spool_id, label))
        if self._check_timer is None:
            self._check_timer = reactor.register_timer(self._check_spools)
        reactor.update_timer(self._check_timer, reactor.monotonic() + AFC_CHECK_DELAY)

    def _check_spools(self, eventtime: float) -> float:
        checks, self._checks = self._checks, []
        lanes = {lane.name: lane for lane in self.afc_lanes()}
        for lane_name, spool_id, label in checks:
            lane = lanes.get(lane_name)
            if lane is not None and getattr(lane, "spool_id", None) != spool_id:
                self.core.gcode.respond_info(
                    f"NFC: AFC did not take Spoolman spool {spool_id} for {label};"
                    " klippy.log has AFC's reason"
                )
        return self.core.reactor.NEVER

    def _afc_assign(
        self,
        scan: Scan,
        lane: Any,
        label: str,
        respond: Callable[[str], Any],
        run_gcode: Callable[[str], Any],
    ) -> None:
        spool = scan.spool
        if spool is not None:
            weight = spool.get("remaining_weight", 1)
            if not getattr(self.afc(), "disable_weight_check", False) and (
                weight is None or weight <= 0
            ):
                # AFC refuses it and clears the lane: leave the lane alone.
                respond(
                    f"NFC: Spoolman spool {spool['id']} ({scan.title()}) has no filament"
                    f" left, which AFC refuses; {label} is left as it was. Set the"
                    " spool's remaining weight in Spoolman and scan it again."
                )
                return
            for other in self.afc_lanes():
                if other is not lane and getattr(other, "spool_id", None) == spool["id"]:
                    # AFC refuses a spool that is still on another lane: it
                    # was moved, so that lane loses it.
                    run_gcode(f"SET_SPOOL_ID LANE={other.name} SPOOL_ID=")
                    respond(f"NFC: spool {int(spool['id'])} left {other.name}")
            run_gcode(f"SET_SPOOL_ID LANE={lane.name} SPOOL_ID={int(spool['id'])}")
            self._check_later(lane.name, spool["id"], label)
            self._bind_spool(scan, spool)
            respond(f"NFC: {label} is now {scan.title()} (Spoolman spool {int(spool['id'])})")
            return
        if getattr(lane, "spool_id", None) is not None:
            # A tag without a Spoolman spool: the lane's old spool goes.
            run_gcode(f"SET_SPOOL_ID LANE={lane.name} SPOOL_ID=")
        material = afc_material(scan.material())
        color = normalize_color(scan.color())
        if material:
            run_gcode(f"SET_MATERIAL LANE={lane.name} MATERIAL={material}")
        if color:
            run_gcode(f"SET_COLOR LANE={lane.name} COLOR={color}")
        what = slot_text(scan, material, color)
        respond(f"NFC: {label} is now {what} (not in Spoolman)")

    # --- one toolhead ------------------------------------------------------

    def _loaded(self):
        helper = getattr(self.sensor, "runout_helper", None)
        return bool(getattr(helper, "filament_present", False))

    def swap_since_bind(self, assigned_at: float | None) -> bool:
        """Whether the filament was swapped since the binding was made.
        Unconditionally true here: the mid-print rebind gate needs
        toolhead evidence, which only some platforms have (the qidi
        platform watches the filament sensor for it)."""
        return True

    def slots(self):
        lanes = self.afc_lanes()
        if lanes:
            return self._afc_slots(lanes)
        return {
            "current": 1,
            "presence": False,
            "slots": {
                1: {
                    "material": self.current["material"],
                    "color": self.current["color"],
                    "loaded": self._loaded(),
                }
            },
        }

    def slot_label(self, slots, n):
        lane = self.afc_lane(n)
        if lane is not None:
            return f"Lane {lane.name}"
        return "The toolhead"

    def slot_word(self, slots):
        return "AFC lane" if self.afc_lanes() else "toolhead"

    def assign(
        self,
        scan: Scan,
        slot_number: int,
        slots: dict[str, Any],
        label: str,
        respond: Callable[[str], Any],
        run_gcode: Callable[[str], Any],
    ) -> None:
        lane = self.afc_lane(slot_number)
        if lane is not None:
            self._afc_assign(scan, lane, label, respond, run_gcode)
            return
        core = self.core
        spool = scan.spool
        material = scan.material() or ""
        color = normalize_color(scan.color()) or ""
        self.current = {"material": material, "color": color}
        core._write_lane_data(1, core._lane_info(scan, material or None, color or None))
        if spool is not None:
            core._set_active_spool(spool["id"])
            self._bind_spool(scan, spool)
            respond(
                f"NFC: {label} now has {scan.title()}"
                f" (Spoolman spool {spool['id']}, now the active spool)"
            )
            return
        text = slot_text(scan, material, color)
        if self.clear_active_spool:
            core._set_active_spool(None)
            respond(f"NFC: {label} now has {text}; not in Spoolman, so no spool is active")
        else:
            respond(f"NFC: {label} now has {text} (not in Spoolman)")

    def lane_data_producer(self):
        """AFC writes lane_data for its lanes; with one toolhead nothing
        does, and valve-tag writes slot 1."""
        return "AFC" if self.afc() is not None else None

    # The move from [ff_nfc] (klipper/install.sh before v0.12).
    migrate_entry = "klipper"
    migrate_old = "ff_nfc"
    migrate_cfg = ("ff_nfc.cfg", NAME + ".cfg", NAME + ".cfg")

    def migrate_extras(self):
        return [rename.running_extras_dir()]

    def migrate_name(self):
        from ..klipper_plugin import PLUGIN_DIR

        config_file = self.printer.get_start_args().get("config_file")
        if not config_file:
            return None
        cfg_old, cfg_new, cfg_source = self.migrate_cfg
        return migrate_files(
            PLUGIN_DIR,
            self.migrate_entry,
            self.migrate_extras(),
            os.path.dirname(os.path.abspath(config_file)),
            self.migrate_old,
            cfg_old,
            cfg_new,
            cfg_source,
        )

    def state_event(self, assigned):
        """A lifecycle event for an assigned printer while idle, or None:
        "unloaded" when filament presence drops (one-shot per drop)."""
        presence = self._loaded()
        previous = self._presence
        self._presence = presence
        if assigned and previous and not presence:
            return "unloaded"
        return None

    def restore_assignment(self):
        """Re-derive an assignment from persisted state after a restart,
        for platforms whose assignment outlives one. Returns (False, None)
        when there is nothing persisted to arm, else (True, event): True
        re-arms the plugin's assignment, and the event (usually "unloaded")
        clears the assignment at once instead of waiting for a drop."""
        return (False, None)

    def clear_assignment(self, label, respond, run_gcode):
        """Drop the spool assignment (NFC_CLEAR, lifecycle events). The
        preset or slot state stays; only the Spoolman side clears."""
        self.current = {"material": "", "color": ""}
        self.core._set_active_spool(None)
        respond(f"NFC: {label} de-registered; no spool is active")

    def status_lines(self):
        lanes = self.afc_lanes()
        if lanes:
            return [f"AFC lanes: {', '.join(lane.name for lane in lanes)}"]
        if self.sensor is None:
            return []
        return [f"Filament sensor: {'filament present' if self._loaded() else 'empty'}"]
