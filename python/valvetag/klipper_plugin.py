"""Klipper side of valve-tag: the [valvetag] config section
(ff_nfc up to v0.11; names.py).

A worker thread owns the reader: it polls for tags, decodes them and looks
them up in Spoolman, then hands each scan to the reactor. The reactor
shows a prompt (Mainsail and Fluidd render Klipper's action:prompt) asking
which slot or lane the spool goes to, and the platform (platforms/) writes
the choice into the printer's slots. Inserting the filament into a free
slot while the prompt is open picks that slot, which also works with
screens that cannot show prompts.

After an assignment the slot's Moonraker lane_data entry gets the spool's
details (lane_data.py), for OrcaSlicer."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable
from typing import Any

from . import decoders, tag_writer
from .decoders import vendors
from .decoders.crypto import key_matches
from .decoders.ndef import NdefRecord, text_message, type2_image
from .lane_tags import OBJECT_NAME as LANE_TAGS_OBJECT
from .lane_tags import LaneTags, reader_details
from .names import LEGACY_NAMES, LOGGER_NAME, NAME
from .platforms import make_platform
from .readers.base import CardSession, ReaderError
from .readers.detect import READER_TYPES, open_reader
from .spoolman import (
    Spoolman,
    SpoolmanError,
    normalize_uid,
    orca_filament_id,
    spool_color,
    spool_title,
    tag_format,
)
from .tag import KIND_TYPE2, TECH_ISO14443A, Filament, Tag

LOGGER = logging.getLogger(LOGGER_NAME)
LANE_DATA_MODES = ("auto", "always", "off")
# The plugin's clone (python/valvetag/ is two levels down).
PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SPOOLMAN_REMOTE_METHOD = "spoolman_set_active_spool"
# Seconds after klippy:ready before an install with the old names moves.
MIGRATE_DELAY = 10.0
# The Klipper object's second name, for consumers from before the rename.
OLD_OBJECT_NAME = "ff_nfc"
INSERT_POLL = 1.0
# Seconds between lifecycle checks (unload, out-of-band preset edits) in
# the reader thread.
LIFECYCLE_POLL = 2.0
# Larger "spool IDs" on tags are not Spoolman's (Spoolman counts from 1).
MAX_SPOOLMAN_ID = 10**7
# Moonraker registers its Spoolman remote method some seconds after Klipper
# is ready: a read in that window waits up to this long for it (once Klipper
# has been ready this long, a missing method means Spoolman is not set up).
SPOOLMAN_STARTUP_WAIT = 30.0
SPOOLMAN_POLL = 0.5
UNSET_MATERIALS = ("NONE", "N/A", "?", "")


class Scan:
    """One tag presented to the reader, decoded and looked up."""

    def __init__(self, tag: Tag, filament: Filament | None, records: list[NdefRecord]) -> None:
        self.tag = tag
        self.filament = filament
        self.records = records
        self.spool: dict | None = None  # Spoolman spool dict
        self.spoolman_note = ""  # why there is no spool, for the prompt
        self.time = time.time()

    @property
    def uid(self) -> str:
        return self.tag.uid_hex

    @property
    def tag_format(self) -> str | None:
        return tag_format(self.tag.kind, self.filament)

    def source(self) -> str:
        """What was scanned, for messages: "tag 04A1..."."""
        return "tag " + self.uid

    def title(self) -> str:
        if self.spool is not None:
            return spool_title(self.spool)
        if self.filament is not None:
            return self.filament.title()
        return self.source()[0].upper() + self.source()[1:]

    def material(self) -> str | None:
        if self.spool is not None:
            return (self.spool.get("filament") or {}).get("material")
        return self.filament.material if self.filament else None

    def color(self) -> str | None:
        if self.spool is not None:
            return spool_color(self.spool)
        return self.filament.color if self.filament else None

    def has_filament_data(self) -> bool:
        return bool(self.material() or self.color())

    def summary(self) -> dict[str, Any]:
        data = {
            "uid": self.uid,
            "tag": self.tag.kind,
            "format": self.filament.fmt if self.filament else None,
            "title": self.title(),
            "material": self.material(),
            "color": self.color(),
            "spool_id": self.spool["id"] if self.spool else None,
            "time": self.time,
        }
        if self.filament is not None:
            data["filament"] = self.filament.as_dict()
        return data


class ValvetagKlipper:
    def __init__(self, config: Any, platform: str = "klipper") -> None:
        # The section's name: valvetag, or an old name (ff_nfc,
        # lanetag_klipper) on an install not moved yet (migrate_name).
        self.name = config.get_name() if hasattr(config, "get_name") else NAME
        merge_legacy_sections(config)
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object("gcode")
        self.webhooks = self.printer.lookup_object("webhooks")

        self.reader_type = config.getchoice("reader", {t: t for t in READER_TYPES}, "auto")
        self.device = config.get("device", "")
        self.baud = config.getint("baud", 115200)
        self.ccid_match = config.get("ccid_reader", "")
        self.poll_interval = config.getfloat("poll_interval", 0.3, minval=0.05)
        self.retry_interval = config.getfloat("retry_interval", 10.0, minval=1.0)
        self.prompt_timeout = config.getfloat("prompt_timeout", 60.0, minval=0.0)
        self.assign_on_insert = config.getboolean("assign_on_insert", True)
        self.scan_while_printing = config.getboolean("scan_while_printing", False)
        self.use_spoolman = config.getboolean("spoolman", True)
        self.auto_create = config.getboolean("spoolman_auto_create", False)
        self.bind_card_uid = config.getboolean("bind_card_uid", True)
        self.match_filament = config.getboolean("spoolman_match_filament", True)
        self.platform = make_platform(platform, self, config)
        self.disabled_formats = [
            f.strip() for f in config.get("disabled_formats", "").split(",") if f.strip()
        ]
        self.scan_gcode = config.get("scan_gcode", "").strip()
        self.scan_error_gcode = config.get("scan_error_gcode", "").strip()
        moonraker_url = config.get("moonraker_url", "http://127.0.0.1:7125")
        self.moonraker_url = moonraker_url
        self.spoolman = Spoolman(moonraker_url)
        self.lane_data_mode = self._lane_data_mode(config)
        lane_data_class = self.platform.lane_data_class
        self.lane_data = (
            lane_data_class(moonraker_url)
            if self.lane_data_mode != "off" and lane_data_class is not None
            else None
        )
        self._yielded_to = None  # the producer last left lane_data to
        self.settings = self._vendor_settings(config)
        self.excluded_ports = []
        for mcu in config.get_prefix_sections("mcu"):
            serial = mcu.get("serial", None)
            if serial:
                self.excluded_ports.append(serial)

        self.enabled = True
        self.reader_name = ""
        self.reader_state = "starting"
        self.reader_error = ""
        self.reader_details = {}  # {"type", "port"} of the open reader
        self.last = None  # last Scan
        self.pending = None  # Scan waiting for a slot
        self.assigned = False  # a spool assignment is in force
        self.assigned_at = None  # when it was made (reactor clock)
        self.assigned_spool_id = None  # the Spoolman id bound to the slot
        self.migration = []  # notes from the move to the new names
        self._lifecycle_last = 0.0
        self.prompt_open = False
        self._prompt_deadline = None
        self._slots_before = {}
        self._timer = None
        self._thread = None
        self._stop = threading.Event()
        self._ready_since = None  # time.monotonic() at klippy:ready
        self._rescan = threading.Event()
        # NFC_WRITE: the job the reader thread writes onto the next tag, and
        # what the status shows about it.
        self._write_job = None
        self._write = None
        self._write_timer = None

        for cmd, desc in (
            ("NFC_STATUS", "Show the NFC reader state and the last scanned tag"),
            (
                "NFC_ASSIGN",
                "Assign the scanned spool to a slot: NFC_ASSIGN SLOT=<n> or LANE=<lane>",
            ),
            ("NFC_CANCEL", "Dismiss the NFC slot prompt"),
            (
                "NFC_CLEAR",
                "De-register the loaded spool: clears the slot binding"
                " and the active spool (the preset stays)",
            ),
            ("NFC_PROMPT", "Show the slot prompt for the last scanned tag again"),
            ("NFC_CREATE_SPOOL", "Add the scanned tag's filament to Spoolman"),
            ("NFC_DUMP", "Print everything read from the last tag (RAW=1 adds memory)"),
            ("NFC_RESCAN", "Read the tag on the reader again"),
            (
                "NFC_TEST_SCAN",
                "Simulate a scan without a reader: TEXT=PLA:FF0000, SPOOL=<id> or UID=<hex>",
            ),
            (
                "NFC_WRITE",
                "Write a spool to the next tag on the reader: NFC_WRITE"
                " SPOOL=<id> or MATERIAL= COLOR= BRAND= NAME="
                " [FORMAT=auto|openspool|openprinttag] [TIMEOUT=<s>]",
            ),
            ("NFC_WRITE_CANCEL", "Stop waiting for a tag to write"),
            ("NFC_ENABLE", "Resume handling scanned tags"),
            ("NFC_DISABLE", "Ignore scanned tags until NFC_ENABLE"),
        ):
            self.gcode.register_command(cmd, getattr(self, "cmd_" + cmd), desc=desc)
        # lane-status-spec section 2.4: registered with the config, before
        # klippy:ready, as UIs read the object list once.
        self.printer.add_object(LANE_TAGS_OBJECT, LaneTags(self))
        self.printer.register_event_handler("klippy:connect", self._handle_connect)
        self.printer.register_event_handler("klippy:ready", self._handle_ready)
        self.printer.register_event_handler("klippy:disconnect", self._handle_disconnect)

    # Configuration --------------------------------------------------------

    def _vendor_settings(self, config: Any) -> dict[str, Any]:
        settings = {}
        for option, name, digest, _length in (
            ("bambu_key", "bambu_key", vendors.BAMBU_KEY_SHA256, None),
            ("creality_key", "creality_key", vendors.CREALITY_KEY_SHA256, 16),
            ("creality_encryption_key", "creality_aes_key", vendors.CREALITY_AES_KEY_SHA256, 16),
            ("snapmaker_key", "snapmaker_key", vendors.SNAPMAKER_KEY_SHA256, None),
        ):
            text = config.get(option, "").strip().replace(" ", "")
            if not text:
                continue
            try:
                key = bytes.fromhex(text)
            except ValueError as exc:
                raise config.error(f"{option} must be hex") from exc
            if not key_matches(key, digest):
                raise config.error(f"{option} is not the expected key (SHA-256 mismatch)")
            settings[name] = key
        keys = []
        for text in config.get("mifare_keys", "").split(","):
            text = text.strip().replace(" ", "")
            if not text:
                continue
            try:
                key = bytes.fromhex(text)
            except ValueError:
                key = b""
            if len(key) != 6:
                raise config.error("mifare_keys entries must be 12 hex digits")
            keys.append(key)
        return {"extra_mifare_keys": keys, **settings}

    # Lifecycle ------------------------------------------------------------

    def _handle_connect(self) -> None:
        self._add_old_object_name()
        self.platform.connect()

    def _add_old_object_name(self) -> None:
        """The object is also printer.ff_nfc, its name up to v0.11: consumers
        written against the old name look the plugin up by it. Added at
        klippy:connect, once every config section is loaded, and only while
        no other object has the name (an [ff_nfc] section left beside
        [valvetag] holds settings under it)."""
        old = OLD_OBJECT_NAME
        if self.name != old and self.printer.lookup_object(old, None) is None:
            self.printer.add_object(old, self)

    def _handle_ready(self) -> None:
        self._ready_since = time.monotonic()
        self.platform.ready()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="valvetag reader")
        self._thread.daemon = True
        self._thread.start()
        self._timer = self.reactor.register_timer(self._tick, self.reactor.NEVER)
        self.migration = []
        self.reactor.register_timer(self._migrate_name, self.reactor.monotonic() + MIGRATE_DELAY)

    # The move to the new names ---------------------------------------------

    def _migrate_name(self, eventtime: float) -> float:
        """Moves an install from the old names (names.py) once: the platform
        renames folders, links and config sections (migrate_name), then
        Klipper restarts under the new name, and Moonraker too when its
        config changed. Not while printing: tried again later."""
        migrate = getattr(self.platform, "migrate_name", None)
        if migrate is None:
            return self.reactor.NEVER
        if self._printing():
            return eventtime + 60.0
        try:
            result = migrate()
        except Exception as exc:
            LOGGER.exception("valvetag: moving to the new name failed")
            self.migration = [f"Moving to the new name valvetag failed: {exc}"]
            return self.reactor.NEVER
        if result is None:
            return self.reactor.NEVER
        if result.get("retry"):
            return eventtime + result["retry"]
        self.migration = list(result.get("notes", []))
        for note in self.migration:
            self.gcode.respond_info("NFC: " + note)
        if result.get("moonraker"):
            self._restart_moonraker()
        if result.get("restart"):
            self.gcode.respond_info(
                "NFC: the install moved to the valvetag names; restarting Klipper"
            )
            self.reactor.register_callback(
                lambda e: self.printer.request_exit("restart"), self.reactor.monotonic() + 2.0
            )
        return self.reactor.NEVER

    def _restart_moonraker(self) -> None:
        """Moonraker restarts itself (POST /server/restart), on a thread,
        a few seconds from now."""
        url = self.moonraker_url.rstrip("/") + "/server/restart"

        def run() -> None:
            time.sleep(5.0)
            try:
                from urllib.request import Request, urlopen

                urlopen(Request(url, data=b"", method="POST"), timeout=10).read()
            except Exception as exc:
                LOGGER.info("valvetag: Moonraker restart: %s", exc)

        thread = threading.Thread(target=run, name="valvetag moonraker restart")
        thread.daemon = True
        thread.start()

    def _handle_disconnect(self) -> None:
        # RESTART builds a new instance in the same process; this one's
        # thread must release the reader first.
        self._stop.set()
        self._rescan.set()
        if self._thread is not None:
            self._thread.join(3.0)
            self._thread = None
        if self._timer is not None:
            self.reactor.unregister_timer(self._timer)
            self._timer = None
        disconnect = getattr(self.platform, "disconnect", None)
        if disconnect is not None:
            disconnect()

    # Reader thread --------------------------------------------------------

    def _post(self, callback: Callable[..., Any], *args: Any) -> None:
        self.reactor.register_async_callback(lambda eventtime: callback(*args))

    def _run(self) -> None:
        reader = None
        last_error = None
        while not self._stop.is_set():
            if reader is None:
                try:
                    reader = open_reader(
                        self.reader_type,
                        self.device,
                        self.baud,
                        self.ccid_match,
                        lambda uid: decoders.mifare_keysets(uid, self.settings),
                        self.excluded_ports,
                    )
                except ReaderError as exc:
                    if str(exc) != last_error:
                        last_error = str(exc)
                        self._post(self._reader_changed, "searching", "", last_error)
                    self._stop.wait(self.retry_interval)
                    continue
                except Exception as exc:
                    LOGGER.exception("valvetag: unexpected error opening the reader")
                    self._post(self._reader_changed, "error", "", str(exc))
                    self._stop.wait(self.retry_interval)
                    continue
                last_error = None
                self._post(
                    self._reader_changed, "connected", reader.describe(), "", reader_details(reader)
                )
            if time.time() - self._lifecycle_last >= LIFECYCLE_POLL:
                self._lifecycle_last = time.time()
                # The swap-evidence watch rides this cadence: a plain
                # sensor-attribute read, safe from this thread.
                watch = getattr(self.platform, "note_filament", None)
                if watch is not None:
                    watch()
                # Marshalled to the reactor: the clear's run_script cannot
                # run from this thread ("cannot switch to a different
                # thread").
                self._post(self._lifecycle_check)
            try:
                if self._rescan.is_set():
                    self._rescan.clear()
                    reader.forget()
                reader.writer = self._tag_writer if self._write_job is not None else None
                tag = reader.poll()
            except ReaderError as exc:
                LOGGER.warning("valvetag: reader lost: %s", exc)
                reader.close()
                reader = None
                self._post(self._reader_changed, "searching", "", str(exc))
                continue
            except Exception:
                LOGGER.exception("valvetag: reader poll failed")
                reader.close()
                reader = None
                self._stop.wait(self.retry_interval)
                continue
            if tag is not None and tag.incomplete:
                # Partial data would set a slot without weight or temperatures.
                self._post(
                    self.gcode.respond_info,
                    f"NFC: the tag left the reader too soon ({tag.describe()}). Hold the spool"
                    " on the reader until it has been read.",
                )
                self._post(self._signal, False)
            elif tag is not None and tag.write_result is not None:
                # Written (or refused) for NFC_WRITE: not a scan.
                self._post(self._write_done, tag.write_result)
            elif tag is not None:
                scan = self._process(tag)
                self._post(self._handle_scan, scan)
            self._rescan.wait(self.poll_interval)
        if reader is not None:
            reader.close()

    def _tag_writer(self, session: CardSession, tag: Tag) -> dict[str, Any] | None:
        """Reader thread, card selected: write the waiting job onto it."""
        job = self._write_job
        if job is None:
            return None
        filament, _records = decoders.decode(tag, self.settings)
        result = {"job": job, "ok": False, "uid": tag.uid_hex}
        reason = tag_writer.refusal(tag, filament.fmt if filament is not None else None)
        if reason:
            result["refused"] = reason
            return result
        try:
            plan = tag_writer.plan(tag, job["data"], job["format"])
        except tag_writer.WriteRefused as exc:
            result["refused"] = str(exc)
            return result
        try:
            size = tag_writer.write_tag(session, tag, plan)
        except tag_writer.WriteFailed as exc:
            result["error"] = str(exc)
            return result
        LOGGER.info(
            "valvetag: wrote %s (%s, %d bytes) to %s",
            job["data"].title(),
            plan.written,
            size,
            tag.describe(),
        )
        result.update(ok=True, written=plan.written, note=plan.note, bytes=size)
        return result

    # Spoolman availability --------------------------------------------------

    def _spoolman_available(self) -> bool:
        methods = getattr(self.webhooks, "_remote_methods", None) or {}
        return self.use_spoolman and SPOOLMAN_REMOTE_METHOD in methods

    def _wait_for_spoolman(self) -> bool:
        """Worker thread: shortly after start-up, give Moonraker time to
        register its Spoolman method before a read skips Spoolman."""
        if not self.use_spoolman or self._ready_since is None:
            return self._spoolman_available()
        deadline = self._ready_since + SPOOLMAN_STARTUP_WAIT
        while not self._spoolman_available():
            if self._stop.is_set() or time.monotonic() >= deadline:
                return False
            self._stop.wait(SPOOLMAN_POLL)
        return True

    def _process(self, tag: Tag) -> Scan:
        """Decode a tag and find its spool (worker thread: a polled read or
        a simulated one)."""
        filament, records = decoders.decode(tag, self.settings, self.disabled_formats)
        scan = Scan(tag, filament, records)
        LOGGER.info(
            "valvetag: read %s -> %s",
            tag.describe(),
            filament.as_dict() if filament else "no filament data",
        )
        if not self._wait_for_spoolman():
            scan.spoolman_note = "" if not self.use_spoolman else "Spoolman not configured"
            return scan
        try:
            # A spool ID on the tag may come from another app (OpenSpool
            # phone apps write timestamps there), so a miss falls back to
            # the tag's UID.
            spool_id = filament.spool_id if filament is not None else None
            if spool_id and 0 < spool_id < MAX_SPOOLMAN_ID:
                try:
                    scan.spool = self.spoolman.get_spool(spool_id)
                except SpoolmanError as exc:
                    LOGGER.info("valvetag: tag spool ID %s: %s", spool_id, exc)
            if scan.spool is None and tag.uid:
                scan.spool = self.spoolman.find_spool_by_uid(tag.uid_hex)
            if scan.spool is None and self.match_filament and filament is not None:
                # Only a single match is taken; bind_card_uid then records
                # this tag on it, so the next scan finds it by UID.
                matches = self.spoolman.find_spools_by_filament(filament)
                if len(matches) == 1:
                    scan.spool = matches[0]
                elif matches:
                    ids = ", ".join(str(s["id"]) for s in matches)
                    scan.spoolman_note = f"{len(matches)} spools match ({ids}); pick it in Spoolman"
                    return scan
            if (
                scan.spool is None
                and self.auto_create
                and filament is not None
                and filament.material
            ):
                scan.spool = self.spoolman.create_spool(
                    filament, tag.uid_hex, tag_format(tag.kind, filament)
                )
                scan.spoolman_note = "added to Spoolman"
            elif scan.spool is None:
                scan.spoolman_note = "not in Spoolman"
        except SpoolmanError as exc:
            scan.spoolman_note = str(exc)
            LOGGER.warning("valvetag: %s", exc)
        return scan

    # Reactor side ---------------------------------------------------------

    def _reader_changed(
        self, state: str, name: str, error: str, details: dict[str, Any] | None = None
    ) -> None:
        previous = self.reader_state
        self.reader_state = state
        self.reader_name = name or self.reader_name
        if details is not None:
            self.reader_details = details
        self.reader_error = error
        if state == "connected":
            self.gcode.respond_info(f"NFC: {name} connected")
        elif previous == "connected":
            self.gcode.respond_info(f"NFC: reader disconnected ({error})")
        else:
            LOGGER.info("valvetag: %s", error)

    def _printing(self) -> bool:
        stats = self.printer.lookup_object("print_stats", None)
        if stats is None:
            return False
        state = stats.get_status(self.reactor.monotonic()).get("state")
        return state in ("printing", "paused")

    def _handle_scan(self, scan: Scan, run_gcode: Callable[[str], Any] | None = None) -> str:
        """Show the prompt for a scan. run_gcode is given when called from a
        G-code command (NFC_TEST_SCAN), where run_script would deadlock.
        Returns what happened: "prompt", "assigned", "disabled",
        "printing" or "no_data". Runs scan_gcode / scan_error_gcode on the
        outcome when set."""
        outcome = self._route_scan(scan, run_gcode)
        if outcome != "disabled":
            self._signal(outcome in ("prompt", "assigned"), run_gcode)
        return outcome

    def _signal(self, good: bool, run_gcode: Callable[[str], Any] | None = None) -> None:
        """The configured feedback G-code for a read (good) or a failed one."""
        script = self.scan_gcode if good else self.scan_error_gcode
        if script:
            try:
                (run_gcode or self.gcode.run_script)(script)
            except Exception as exc:
                self.gcode.respond_info(
                    f"NFC: {'scan_gcode' if good else 'scan_error_gcode'} failed: {exc}"
                )

    def _route_scan(self, scan: Scan, run_gcode: Callable[[str], Any] | None) -> str:
        self.last = scan
        if not self.enabled:
            return "disabled"
        if self._printing() and not self.scan_while_printing:
            self.gcode.respond_info(f"NFC: read {scan.title()} (ignored while printing)")
            return "printing"
        if self._printing() and not self._rebind_allowed(scan):
            self.gcode.respond_info(
                f"NFC: read {scan.title()} mid-print; no unload or runout since "
                "the last bind, so the binding stays"
            )
            return "printing"
        if not scan.has_filament_data() and scan.spool is None:
            note = f" (Spoolman: {scan.spoolman_note})" if scan.spoolman_note else ""
            self.gcode.respond_info(
                f"NFC: {scan.source()} has no filament data{note}. NFC_DUMP shows what was read."
            )
            return "no_data"
        slots = self._slots()
        if len(slots["slots"]) <= 1:
            self._assign_outside_command(scan, 1, run_gcode)
            return "assigned"
        self.pending = scan
        self._snapshot_slots(slots)
        self._show_prompt(scan, slots)
        return "prompt"

    def _rebind_allowed(self, scan: Scan) -> bool:
        """Mid-print rebind policy: with scan_while_printing, the tapped
        spool takes over only when the platform saw the filament leave
        since this spool was bound (an unload or runout pulls it past the
        toolhead sensor). Tapping the bound spool again is a refresh, and
        there is nothing to protect when nothing is bound. Platforms
        without the hook keep the unrestricted behavior."""
        if not self.assigned:
            return True
        spool_id = (scan.spool or {}).get("id")
        if spool_id is not None and spool_id == self.assigned_spool_id:
            return True
        swap = getattr(self.platform, "swap_since_bind", None)
        if swap is None:
            return True
        return bool(swap(self.assigned_at))

    # Slots ----------------------------------------------------------------

    def _slots(self) -> dict[str, Any]:
        """{"current", "presence",
        "slots": {n: {"material", "color", "loaded"}}, ...} from the platform."""
        return self.platform.slots()

    def _snapshot_slots(self, slots: dict[str, Any]) -> None:
        self._slots_before = {n: s["loaded"] for n, s in slots["slots"].items()}

    def _lane_slot(self, lane: str | None) -> int | None:
        """The slot a producer's lane name stands for, or None. The platform
        knows its producer's names first (AFC lanes); otherwise lane<n> is
        slot n."""
        lane = (lane or "").strip()
        find = getattr(self.platform, "lane_slot", None)
        slot = find(lane) if find is not None else None
        if slot is None:
            match = re.match(r"^lane(\d+)$", lane)
            if match:
                slot = int(match.group(1))
        if slot is None or slot not in self._slots()["slots"]:
            return None
        return slot

    def _slot_label(self, slots: dict[str, Any], n: int) -> str:
        return self.platform.slot_label(slots, n)

    # Prompt ---------------------------------------------------------------

    def _prompt(self, line: str) -> None:
        self.gcode.respond_raw("// action:" + line.replace("\n", " "))

    def _show_prompt(
        self,
        scan: Scan,
        slots: dict[str, Any] | None = None,
        keep_deadline: bool = False,
    ) -> None:
        slots = slots or self._slots()
        create_spool = bool(
            scan.spool is None
            and scan.filament is not None
            and scan.filament.material
            and self._spoolman_available()
        )
        self._show_web_prompt(scan, slots, create_spool)
        if not keep_deadline:
            self._prompt_deadline = (
                self.reactor.monotonic() + self.prompt_timeout if self.prompt_timeout else None
            )
        if self._timer is not None:
            self.reactor.update_timer(self._timer, self.reactor.monotonic() + INSERT_POLL)

    def _slot_hint(self, slots: dict[str, Any]) -> str:
        hint = f"Choose the {self.platform.slot_word(slots)}"
        if self.assign_on_insert and slots["presence"]:
            hint += ", or insert the filament into an empty one"
        return hint

    def _show_web_prompt(self, scan: Scan, slots: dict[str, Any], create_spool: bool) -> None:
        def clean(text: str) -> str:
            return text.replace("|", "/")

        self._prompt(f"prompt_begin NFC: {clean(scan.title())}")
        details = []
        color = scan.color()
        if color:
            details.append("#" + color)
        if scan.filament is not None and scan.filament.nozzle_temp:
            details.append(f"{int(scan.filament.nozzle_temp)} C")
        if scan.spool is not None:
            details.append(f"Spoolman spool {int(scan.spool['id'])}")
        elif scan.spoolman_note:
            details.append(scan.spoolman_note)
        if scan.filament is not None:
            details.append(scan.filament.fmt + " tag")
        self._prompt(f"prompt_text {clean(' - '.join(details))}")
        self._prompt(f"prompt_text {self._slot_hint(slots)}")
        numbers = sorted(slots["slots"])
        for index, n in enumerate(numbers):
            if index % 4 == 0:
                self._prompt("prompt_button_group_start")
            slot = slots["slots"][n]
            label = self._slot_label(slots, n)
            if slot["material"] and slot["material"].upper() not in UNSET_MATERIALS:
                label += ": " + slot["material"]
            style = "primary" if not slot["loaded"] else "secondary"
            self._prompt(f"prompt_button {clean(label)}|NFC_ASSIGN SLOT={n}|{style}")
            if index % 4 == 3 or index == len(numbers) - 1:
                self._prompt("prompt_button_group_end")
        if create_spool:
            self._prompt("prompt_footer_button Add to Spoolman|NFC_CREATE_SPOOL|info")
        self._prompt("prompt_footer_button Cancel|NFC_CANCEL|error")
        self._prompt("prompt_show")
        self.prompt_open = True

    def _close_prompt(self) -> None:
        if self.prompt_open:
            self._prompt("prompt_end")
        self.prompt_open = False
        self.pending = None
        self._prompt_deadline = None
        if self._timer is not None:
            self.reactor.update_timer(self._timer, self.reactor.NEVER)

    def _tick(self, eventtime: float) -> float:
        """While a prompt is open: time it out, and assign the spool to a
        slot that filament was just inserted into."""
        if self.pending is None:
            return self.reactor.NEVER
        if self._prompt_deadline is not None and eventtime > self._prompt_deadline:
            self.gcode.respond_info(f"NFC: no slot chosen for {self.pending.title()}")
            self._close_prompt()
            return self.reactor.NEVER
        if self.assign_on_insert:
            slots = self._slots()
            if slots["presence"]:
                for n, slot in sorted(slots["slots"].items()):
                    if slot["loaded"] and not self._slots_before.get(n, True):
                        scan = self.pending
                        self._close_prompt()
                        self._assign_outside_command(scan, n)
                        return self.reactor.NEVER
                self._snapshot_slots(slots)
        return eventtime + INSERT_POLL

    # Assignment -----------------------------------------------------------

    def _assign_outside_command(
        self, scan: Scan, slot_number: int, run_gcode: Callable[[str], Any] | None = None
    ) -> None:
        """Assign from a reactor callback rather than a G-code command."""
        try:
            self._assign(
                scan, slot_number, self.gcode.respond_info, run_gcode or self.gcode.run_script
            )
        except Exception as exc:
            self.gcode.respond_info(f"NFC: {exc}")

    def _assign(
        self,
        scan: Scan,
        slot_number: int,
        respond: Callable[[str], Any],
        run_gcode: Callable[[str], Any] | None = None,
    ) -> None:
        """Write a scanned spool into a slot. run_gcode is
        run_script_from_command inside G-code commands and run_script from
        reactor callbacks."""
        run_gcode = run_gcode or self.gcode.run_script_from_command
        slots = self._slots()
        if slot_number not in slots["slots"]:
            raise self.printer.command_error(f"NFC: there is no slot {slot_number}")
        label = self._slot_label(slots, slot_number)
        self.platform.assign(scan, slot_number, slots, label, respond, run_gcode)
        self.assigned = True
        self.assigned_at = self.reactor.monotonic()
        self.assigned_spool_id = (scan.spool or {}).get("id")

    def _lane_info(self, scan: Scan, material: str | None, color: str | None) -> dict[str, Any]:
        """What lane_data gets about a scanned spool in a slot."""
        info = {
            "material": material,
            "color": color,
            "name": scan.title(),
            "uid": scan.uid if scan.tag.uid else "",
        }
        if scan.spool is not None:
            filament = scan.spool.get("filament") or {}
            info["spool_id"] = scan.spool["id"]
            info["vendor"] = (filament.get("vendor") or {}).get("name")
            info["nozzle_temp"] = filament.get("settings_extruder_temp")
            info["bed_temp"] = filament.get("settings_bed_temp")
            info["filament_id"] = orca_filament_id(scan.spool)
        if scan.filament is not None:
            info["vendor"] = info.get("vendor") or scan.filament.brand
            info["nozzle_temp"] = info.get("nozzle_temp") or scan.filament.nozzle_temp
            info["bed_temp"] = info.get("bed_temp") or scan.filament.bed_temp
        return info

    @staticmethod
    def _lane_data_mode(config: Any) -> str:
        """auto: write lane_data only where no producer does (lane-status-spec:
        a tag reader hands its data to the producer); always: write it anyway;
        off: never. True and False are auto and off."""
        value = str(config.get("lane_data", "auto")).strip().lower()
        value = {
            "true": "auto",
            "yes": "auto",
            "on": "auto",
            "1": "auto",
            "false": "off",
            "no": "off",
            "0": "off",
        }.get(value, value)
        if value not in LANE_DATA_MODES:
            raise config.error(
                f"[valvetag] lane_data must be one of {', '.join(LANE_DATA_MODES)}, not {value!r}"
            )
        return value

    def lane_data_producer(self) -> str | None:
        """What writes this printer's lane_data from its own slots (AFC), or
        None where nothing does."""
        producer = getattr(self.platform, "lane_data_producer", None)
        return producer() if producer is not None else None

    def _write_lane_data(self, slot_number: int, info: dict[str, Any]) -> None:
        if self.lane_data is None:
            return
        if self.lane_data_mode == "auto":
            producer = self.lane_data_producer()
            if producer is not None:
                # The spool went to the producer (SET_SPOOL_ID, the slot's
                # color and material), which writes the record.
                if producer != self._yielded_to:
                    self._yielded_to = producer
                    LOGGER.info(
                        "valvetag: %s writes lane_data; valve-tag leaves it alone"
                        " (lane_data: always writes it anyway)",
                        producer,
                    )
                return
        self.lane_data.write_later(slot_number, info)

    def _set_active_spool(self, spool_id: int | None) -> None:
        try:
            self.webhooks.call_remote_method(SPOOLMAN_REMOTE_METHOD, spool_id=spool_id)
        except Exception as exc:
            LOGGER.info("valvetag: could not set the active spool: %s", exc)

    def _in_background(self, fn: Callable[..., Any], *args: Any) -> None:
        def run() -> None:
            try:
                fn(*args)
            except SpoolmanError as exc:
                LOGGER.warning("valvetag: %s", exc)

        thread = threading.Thread(target=run, name="valvetag spoolman")
        thread.daemon = True
        thread.start()

    def _wait_background(self, fn: Callable[..., Any], *args: Any) -> Any:
        """Run a blocking Spoolman call on a thread while the reactor keeps
        running, and return its result (inside a G-code command)."""
        completion = self.reactor.completion()

        def run() -> None:
            try:
                result = (fn(*args), None)
            except Exception as exc:
                result = (None, exc)
            self.reactor.async_complete(completion, result)

        thread = threading.Thread(target=run, name="valvetag spoolman")
        thread.daemon = True
        thread.start()
        result, error = completion.wait(
            self.reactor.monotonic() + 40.0, (None, SpoolmanError("Spoolman did not answer"))
        )
        if error is not None:
            raise self.printer.command_error(f"NFC: {error}")
        return result

    # G-code commands ------------------------------------------------------

    def cmd_NFC_ASSIGN(self, gcmd: Any) -> None:
        scan = self.pending
        if scan is None:
            raise gcmd.error("NFC: no scanned tag is waiting for a slot; scan it again")
        lane = gcmd.get("LANE", None)
        if lane is not None:
            # lane_tags' assign (lane-status-spec section 2.4): the
            # producer's lane name.
            slot = self._lane_slot(lane)
            if slot is None:
                raise gcmd.error(f"NFC: there is no lane {lane!r} here")
        else:
            slot = gcmd.get_int("SLOT", minval=1)
        self._close_prompt()
        self._assign(scan, slot, gcmd.respond_info)

    def cmd_NFC_CANCEL(self, gcmd: Any) -> None:
        self._close_prompt()

    def cmd_NFC_CLEAR(self, gcmd: Any) -> None:
        self._lifecycle_check("manual", self.gcode.run_script_from_command)

    def _lifecycle_check(
        self, reason: str | None = None, run_gcode: Callable[[str], Any] | None = None
    ) -> None:
        """Worker thread + NFC_CLEAR: drop the assignment when the platform
        reports a lifecycle event ("unloaded", "edited") or on request.
        The slot 16 preset (or the platform's equivalent state) stays; only
        the Spoolman side clears. run_gcode must match the calling context:
        gcode.run_script from this worker thread, run_script_from_command
        from a G-code handler (a plain run_script nested in a command
        wedges the script runner)."""
        if reason is None:
            if not self.assigned and not self._printing():
                # A restart forgets the in-memory assignment; a platform
                # whose assignment is persisted re-arms here (and may
                # report the unload that happened while klippy was down).
                # Not every platform roots at KlipperPlatform, so the hook
                # is optional (like disconnect).
                restore = getattr(self.platform, "restore_assignment", None)
                if restore is not None:
                    armed, event = restore()
                    if armed:
                        self.assigned = True
                        self.assigned_at = self.reactor.monotonic()
                        reason = event
            if not reason:
                if not self.assigned or self._printing():
                    return
                reason = self.platform.state_event(True)
                if not reason:
                    return
        slots = self._slots()
        label = self._slot_label(slots, 1) if slots["slots"] else "the printer"

        def respond(message: str) -> None:
            self.gcode.respond_info(message)

        try:
            self.platform.clear_assignment(label, respond, run_gcode or self.gcode.run_script)
        except Exception as exc:
            self.gcode.respond_info(f"NFC: {exc}")
            return
        self.assigned = False
        self.assigned_at = None
        self.assigned_spool_id = None
        messages = {
            "unloaded": "NFC: filament unloaded; the spool assignment was cleared",
            "edited": "NFC: the preset changed outside valve-tag; the spool assignment was cleared",
        }
        if reason in messages:
            self.gcode.respond_info(messages[reason])

    def cmd_NFC_PROMPT(self, gcmd: Any) -> None:
        if self.last is None:
            raise gcmd.error("NFC: no tag has been scanned yet")
        self.pending = self.last
        slots = self._slots()
        self._snapshot_slots(slots)
        self._show_prompt(self.last, slots)

    def cmd_NFC_CREATE_SPOOL(self, gcmd: Any) -> None:
        scan = self.pending or self.last
        if scan is None or scan.filament is None or not scan.filament.material:
            raise gcmd.error("NFC: the last tag has no filament data to add")
        if scan.spool is not None:
            raise gcmd.error(f"NFC: the tag is already Spoolman spool {int(scan.spool['id'])}")
        if not self._spoolman_available():
            raise gcmd.error("NFC: Spoolman is not configured in Moonraker")
        scan.spool = spool = self._wait_background(
            self.spoolman.create_spool, scan.filament, scan.uid, scan.tag_format
        )
        scan.spoolman_note = ""
        gcmd.respond_info(f"NFC: added Spoolman spool {int(spool['id'])} ({scan.title()})")
        if self.pending is scan:
            self._show_prompt(scan)

    def cmd_NFC_STATUS(self, gcmd: Any) -> None:
        lines = [
            f"NFC reader: {self.reader_name or self.reader_state}"
            f"{'' if self.enabled else ' (disabled)'}"
        ]
        if self.reader_state != "connected" and self.reader_error:
            lines.append(f"  {self.reader_error}")
        for problem in list(self.migration) + self.platform.status_lines():
            lines.append(f"  {problem}")
        if self.lane_data_mode == "off":
            lines.append("lane_data: off")
        elif self.lane_data_mode == "always":
            lines.append("lane_data: always written by valve-tag")
        else:
            producer = self.lane_data_producer()
            detail = (
                f"written by {producer}; valve-tag hands the spool to it"
                if producer
                else "written by valve-tag (no producer here)"
            )
            lines.append(f"lane_data: {detail}")
        if self.last is not None:
            age = time.time() - self.last.time
            lines.append(f"Last scan ({self.last.source()}), {int(age)}s ago: {self.last.title()}")
        if self.pending is not None:
            lines.append(f"Waiting for a slot for {self.pending.title()}")
        lines.append(
            "Formats: "
            + ", ".join(name for name in decoders.FORMAT_NAMES if name not in self.disabled_formats)
        )
        keys = [
            f"{k.split('_')[0].title()} ({'config' if k in self.settings else 'built in'})"
            for k in ("bambu_key", "creality_key", "snapmaker_key")
        ]
        lines.append("Vendor keys: " + ", ".join(keys))
        gcmd.respond_info("\n".join(lines))

    def cmd_NFC_DUMP(self, gcmd: Any) -> None:
        scan = self.last
        if scan is None:
            raise gcmd.error("NFC: no tag has been scanned yet")
        lines = [f"Tag: {scan.tag.describe()} ({scan.tag.reader})"]
        if scan.tag.sector_keys:
            opened = ", ".join(
                f"{sector}={key}" for sector, key in sorted(scan.tag.sector_keys.items())
            )
            lines.append("Sectors opened: " + opened)
        for record in scan.records:
            if record.is_uri():
                lines.append(f"NDEF URI: {record.uri()}")
            elif record.is_text() or record.mime in ("application/json", "text/plain"):
                lines.append(f"NDEF {record.mime or 'text'}: {record.text()[:200]}")
            else:
                lines.append(f"NDEF {record.mime or record.type!r}: {len(record.payload)} bytes")
        if scan.filament is not None:
            for key, value in sorted(scan.filament.as_dict().items()):
                lines.append(f"  {key}: {value}")
        else:
            lines.append("No known filament format")
        if scan.spool is not None:
            lines.append(f"Spoolman spool {int(scan.spool['id'])}: {spool_title(scan.spool)}")
        elif scan.spoolman_note:
            lines.append(f"Spoolman: {scan.spoolman_note}")
        if gcmd.get_int("RAW", 0):
            memory = scan.tag.memory or scan.tag.ndef or b""
            for offset in range(0, len(memory), 16):
                lines.append(f"{offset:04X}: {memory[offset : offset + 16].hex(' ')}")
        gcmd.respond_info("\n".join(lines))

    def cmd_NFC_RESCAN(self, gcmd: Any) -> None:
        self._rescan.set()
        gcmd.respond_info("NFC: reading the tag on the reader again")

    def cmd_NFC_TEST_SCAN(self, gcmd: Any) -> None:
        """Run a made-up tag through decoding, Spoolman lookup and the prompt,
        to try the plugin before a reader is attached."""
        uid_text = gcmd.get("UID", "04A1B2C3D4E5F6")
        uid = bytes.fromhex(normalize_uid(uid_text) or "04A1B2C3D4E5F6")
        text = gcmd.get("TEXT", "")
        spool = gcmd.get_int("SPOOL", 0)
        if spool:
            text = f"SPOOL:{spool}"
        message = text_message(text) if text else b""
        tag = Tag(
            uid,
            TECH_ISO14443A,
            KIND_TYPE2,
            type2_image(message, uid),
            sak=0x00,
            reader="NFC_TEST_SCAN",
        )
        scan = self._wait_background(self._process, tag)
        self._handle_scan(scan, self.gcode.run_script_from_command)

    def cmd_NFC_WRITE(self, gcmd: Any) -> None:
        if self.reader_state != "connected":
            raise gcmd.error("NFC: no reader is connected")
        fmt = gcmd.get("FORMAT", tag_writer.FORMAT_AUTO).strip().lower()
        if fmt not in tag_writer.FORMATS:
            raise gcmd.error(f"NFC: FORMAT must be one of {', '.join(tag_writer.FORMATS)}")
        spool_id = gcmd.get_int("SPOOL", 0, minval=0)
        spool = None
        if spool_id:
            if not self._spoolman_available():
                raise gcmd.error("NFC: Spoolman is not configured in Moonraker")
            spool = self._wait_background(self.spoolman.get_spool, spool_id)
            data = tag_writer.SpoolData.from_spoolman(spool)
        else:
            material = gcmd.get("MATERIAL", "").strip()
            if not material:
                raise gcmd.error("NFC: give SPOOL=<id> or MATERIAL=")
            data = tag_writer.SpoolData(
                material=material,
                color=gcmd.get("COLOR", None),
                brand=gcmd.get("BRAND", ""),
                name=gcmd.get("NAME", ""),
                nozzle_temp=gcmd.get_int("NOZZLE_TEMP", 0, minval=0),
                bed_temp=gcmd.get_int("BED_TEMP", 0, minval=0),
                weight=gcmd.get_int("WEIGHT", 0, minval=0),
            )
        timeout = gcmd.get_float("TIMEOUT", 60.0, minval=5.0, maxval=600.0)
        self._end_write(None)
        self._write_job = {"data": data, "format": fmt, "spool": spool}
        self._write = {
            "state": "waiting",
            "title": data.title(),
            "format": fmt,
            "spool": spool_id or None,
            "timeout": timeout,
            "message": "Hold a tag to the reader",
        }
        self._write_timer = self.reactor.register_timer(
            self._write_timeout, self.reactor.monotonic() + timeout
        )
        self._rescan.set()  # a tag already on the reader is written too
        gcmd.respond_info(
            f"NFC: hold a tag to the reader to write {data.title()} ({int(timeout)}s)"
        )

    def cmd_NFC_WRITE_CANCEL(self, gcmd: Any) -> None:
        if self._write_job is not None:
            self._end_write("failed", "Cancelled")
            gcmd.respond_info("NFC: tag write cancelled")

    def _end_write(self, state: str | None, message: str = "") -> None:
        self._write_job = None
        if self._write_timer is not None:
            self.reactor.unregister_timer(self._write_timer)
            self._write_timer = None
        if state is not None and self._write is not None:
            self._write = dict(self._write, state=state, message=message)

    def _write_timeout(self, eventtime: float) -> float:
        self._write_timer = None
        if self._write_job is not None:
            self._end_write("failed", "No tag was written in time")
            self.gcode.respond_info("NFC: no tag was written in time")
        return self.reactor.NEVER

    def _write_done(self, result: dict[str, Any]) -> None:
        job = result.get("job")
        if job is None or job is not self._write_job:
            return
        if result.get("ok"):
            message = f"Wrote {result['written']}"
            if result.get("note"):
                message += f" (left out: {result['note']})"
            self._end_write("done", message)
            write = self._write
            if write is not None:
                write["written"] = result["written"]
            self.gcode.respond_info(f"NFC: {message} to tag {result.get('uid', '')}")
            self._signal(True)
            return
        if result.get("refused"):
            message = f"{result['refused']}. Hold another tag to the reader."
        else:
            error = result.get("error", "unknown error")
            message = f"Writing failed: {error}. Take the tag away and hold it to the reader again."
        self._write = dict(self._write or {}, message=message)
        self.gcode.respond_info(f"NFC: {message}")
        self._signal(False)

    def cmd_NFC_ENABLE(self, gcmd: Any) -> None:
        self.enabled = True
        gcmd.respond_info("NFC: scanning enabled")

    def cmd_NFC_DISABLE(self, gcmd: Any) -> None:
        self.enabled = False
        self._close_prompt()
        gcmd.respond_info("NFC: scanning disabled")

    def get_status(self, eventtime: float) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "reader": self.reader_name,
            "state": self.reader_state,
            "error": self.reader_error,
            "pending": self.pending is not None,
            "last": self.last.summary() if self.last is not None else None,
            # NFC_WRITE: state waiting|done|failed, title, format, message.
            "write": self._write,
        }


def merge_legacy_sections(config: Any) -> list[str]:
    """Settings left in a section with an old name ([ff_nfc] in user.cfg or
    local.cfg) still apply: each option this section doesn't set itself is
    copied in (and the old section's options count as used, so Klipper
    takes the section)."""
    fileconfig = getattr(config, "fileconfig", None)
    section = config.get_name() if hasattr(config, "get_name") else None
    if fileconfig is None or section is None:
        return []
    merged = []
    for legacy in LEGACY_NAMES:
        if legacy == section or not config.has_section(legacy):
            continue
        old = config.getsection(legacy)
        for option in old.get_prefix_options(""):
            value = old.get(option)
            if not fileconfig.has_option(section, option):
                fileconfig.set(section, option, value)
                merged.append(option)
        LOGGER.info("valvetag: settings from [%s] used: %s", legacy, ", ".join(merged) or "none")
    return merged


def load_config(config: Any, platform: str = "klipper") -> ValvetagKlipper:
    return ValvetagKlipper(config, platform)
