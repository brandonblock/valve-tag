"""Moonraker lane_data: what OrcaSlicer reads per slot.

After a tag assignment valve-tag adds the spool's details to the
slot's entry - Spoolman spool ID, vendor, temperatures - keeping every
other key, so other writers' fields survive.

Entries are found by their "lane" field ("0" for the first slot), because
the key differs between printers."""

from __future__ import annotations

import datetime
import json
import logging
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .names import LOGGER_NAME

LOGGER = logging.getLogger(LOGGER_NAME)

NAMESPACE = "lane_data"
TIMEOUT = 10.0
# Written at once and again after a short delay, so the entry lands after
# any other writer's mirror of the slot change.
DELAY = 5.0
# The tag keys before: ff_nfc_ up to v0.11 (names.py). Read, and replaced
# when the entry is written again.
UID_KEY, NAME_KEY = "lanetag_uid", "lanetag_name"
LEGACY_UID_KEYS = ("ff_nfc_uid",)
LEGACY_KEYS = LEGACY_UID_KEYS + ("ff_nfc_name",)


def entry_key(entries: dict[str, Any], slot: int) -> str:
    """Key of the lane_data entry for a 1-based slot."""
    lane = str(slot - 1)
    for key, value in sorted(entries.items()):
        if isinstance(value, dict) and str(value.get("lane")) == lane:
            return key
    return f"lane{slot}"


# Keys other writers keep about the spool in a slot. They describe the
# previous spool once a different one is assigned, and an entry holding
# "vendor" or "spool_name" may be another writer's record rather than
# ours, so this module writes only the shared spellings (vendor_name, name).
SPOOL_KEYS = (
    "name",
    "spool_name",
    "vendor",
    "color_name",
    "spoolman_vendor_id",
    "scan_time",
    "remaining_weight_g",
    "total_weight_g",
    "filament_id",
)


def same_spool(existing: dict[str, Any], info: dict[str, Any]) -> bool:
    if existing.get("spool_id") and info.get("spool_id"):
        return existing["spool_id"] == info["spool_id"]
    if not info.get("uid"):
        return False
    return any(existing.get(key) == info["uid"] for key in (UID_KEY,) + LEGACY_UID_KEYS)


def lane_value(existing: dict[str, Any] | None, slot: int, info: dict[str, Any]) -> dict[str, Any]:
    """The new entry: existing keys kept, the spool's details set. info has
    material, color (RRGGBB), and optionally spool_id, vendor, name,
    nozzle_temp, bed_temp, uid, filament_id. For a different spool than
    before, other writers' details about the old one are dropped; the same
    spool keeps another writer's filament_id when info has none."""
    value = dict(existing) if isinstance(existing, dict) else {}
    if not same_spool(value, info):
        for key in list(value):
            if key in SPOOL_KEYS:
                del value[key]
        if info.get("name"):
            value["name"] = info["name"]
    elif "spool_name" not in value:
        value.pop("vendor", None)  # written by older versions of this module
    value["lane"] = str(slot - 1)
    if info.get("material"):
        value["material"] = info["material"]
    if info.get("color"):
        value["color"] = "#" + info["color"].lstrip("#").upper()
    if info.get("spool_id"):
        value["spool_id"] = info["spool_id"]
    else:
        value.pop("spool_id", None)  # the previous spool's
    for key in ("nozzle_temp", "bed_temp"):
        if info.get(key):
            value[key] = info[key]
        else:
            value.pop(key, None)
    if info.get("vendor"):
        value["vendor_name"] = info["vendor"]
    else:
        value.pop("vendor_name", None)
    if info.get("filament_id"):
        # OrcaSlicer's preset match key, from the Spoolman filament.
        value["filament_id"] = info["filament_id"]
    for key in LEGACY_KEYS:
        value.pop(key, None)
    value[NAME_KEY] = info.get("name") or ""
    value[UID_KEY] = info.get("uid") or ""
    if info.get("scan_time"):
        # When the spool was set, so UIs can order this record against an
        # edit made on a screen.
        value["scan_time"] = info["scan_time"]
    return value


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class LaneData:
    timeout = TIMEOUT

    def __init__(self, moonraker_url: str) -> None:
        self.url = moonraker_url.rstrip("/") + "/server/database/item"

    def _request(
        self,
        method: str,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:
        url = self.url + ("?" + urllib.parse.urlencode(query) if query else "")
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            url, data=data, method=method, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.load(response)

    def entries(self) -> dict[str, Any]:
        try:
            reply = self._request("GET", {"namespace": NAMESPACE})
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # the namespace does not exist yet
                return {}
            raise
        return (reply.get("result") or {}).get("value") or {}

    def write(self, slot: int, info: dict[str, Any]) -> str:
        entries = self.entries()
        key = entry_key(entries, slot)
        existing = entries.get(key)
        value = lane_value(existing, slot, info)
        if value != existing:
            self._request("POST", body={"namespace": NAMESPACE, "key": key, "value": value})
        return key

    def write_later(
        self, slot: int, info: dict[str, Any], delay: float = DELAY
    ) -> list[threading.Timer]:
        """write() at once and again after delay, on timer threads; failures
        are only logged."""
        info = dict(info, scan_time=info.get("scan_time") or utc_now())

        def run() -> None:
            try:
                key = self.write(slot, info)
                LOGGER.info("valvetag: lane_data %s set for slot %d", key, slot)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                LOGGER.warning("valvetag: could not write lane_data for slot %d: %s", slot, exc)

        timers = [threading.Timer(0, run), threading.Timer(delay, run)]
        for timer in timers:
            timer.daemon = True
            timer.start()
        return timers
