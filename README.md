<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo/valvetag-logo-dark.svg">
  <img alt="valve-tag" src="docs/logo/valvetag-logo.svg" width="520">
</picture>

# valve-tag

NFC/RFID filament tags for Qidi printers running Valve Oil (Max 3,
Max 4, Plus4, ...): the external spool (slot 16), via the `qidi`
platform. Built and tested for the Max 4.

Tell the printer which spool you are loading by holding a tagged spool to
a USB reader plugged into the printer.

The spool's material and color go to the loaded slot, and with
Spoolman set up the slot also gets the Spoolman spool. On a printer with
several slots or lanes, a prompt asks where the spool goes; with one
toolhead, a scan assigns directly.

```
NFC tag -> decode (OpenSpool, OpenPrintTag, TigerTag, ...)
       -> look up in Spoolman (spool ID from the tag or the tag's UID)
       -> one slot: assigned directly; several: prompt or insert filament
       -> Qidi on Valve Oil: SAVE_VARIABLE slot 16 + VO_SPOOLMAN_SLOT
          other Klipper: active spool (+ SET_SPOOL_ID on AFC lanes)
```

**A hard fork of [lanetag-klipper](https://github.com/DIEHARDave/lanetag-klipper)
carrying its own name.** The plugin began life as `ff_nfc`, was renamed
`lanetag_klipper` in lanetag-klipper v0.12.0, and is now `valvetag`: the
`[valvetag]` section, Klipper object and extras module. Installs on the
old names move over by themselves (the installer rewrites includes, links
and the Moonraker entry; see [The name](#the-name)). The `NFC_*`
commands are unchanged.

> **Status:** tested end to end on a **Qidi Max 4 running Valve Oil** with
> the **ACR1552U** reader: tag reads, Spoolman binding, slot 16 written,
> NFC_CLEAR, unload auto-clear, mid-print rebind and live deduction all
> hardware-verified, with the decoders, the qidi platform, the installer
> family and the USB plumbing under unit tests. Reports are very welcome
> (see [Reporting a tag](#reporting-a-tag)).

## Readers

| Reader | Connection | Tags | Notes |
|--------|------------|------|-------|
| **ACR1552U** | USB (CCID) | ISO 14443A + ISO 15693 | Plug in. Driven directly over usbfs; no pcscd needed. |
| **ACR122U** | USB (CCID) | ISO 14443A | Tested. MIFARE Classic is read through its internal PN532. |
| Other PC/SC readers: ACR1252U, ACR1255U, Identiv, ... | USB (CCID) | depends on the reader | Same driver: any reader with the PC/SC Part 3 storage-card commands. |
| **PN532** | USB-serial adapter (CH340, CP210x, PL2303, FTDI) | ISO 14443A | Tested with an all-in-one USB-C "PN532 V2.0" board (CH340E, HSU wired in). On other boards, set **HSU/UART** mode (both switches off on the common red and blue boards). Cannot read ISO 15693 (OpenPrintTag). |
| **[LaneTag Bridge](https://github.com/DIEHARDave/lanetag-bridge)** (lanetag-bridge) | USB: an ESP32 or XIAO SAMD21/RP2350 board with a PN532 (I2C or UART), an RC522 or a PN5180 (both SPI), which valve-tag sees as a PN532 | ISO 14443A | One small board for any of the three chips; no setting needed (`reader: auto` or `pn532`). Tested with a PN532 on an ESP32-C3; RC522 and PN5180 untested on hardware. See [LaneTag Bridge](#usb-bridge-for-pn532-rc522-and-pn5180). |
| **PN5180** | USB through [LaneTag Bridge](#usb-bridge-for-pn532-rc522-and-pn5180) | ISO 14443A (ISO 15693 not yet through the bridge) | The PN5180 has no USB of its own. Through the bridge it reads like a PN532; valve-tag does not use the bridge's ISO 15693 commands yet, so OpenPrintTag needs an ACR1552U for now. |
| **RC522** (MFRC522) | USB through [LaneTag Bridge](#usb-bridge-for-pn532-rc522-and-pn5180) | ISO 14443A | SPI only, so it needs the bridge. Power it from 3.3 V. Cannot read ISO 15693 (OpenPrintTag). |

`reader: auto` (the default) uses the first CCID reader it finds, then probes
USB-serial adapters for a PN532 (a LaneTag Bridge answers as one,
whatever chip it carries) or a PN5180/RC522 bridge. It never probes serial
ports that a Klipper MCU uses, or ports from unknown USB vendors.

On a kernel without USB serial drivers (`ch341`, `cp210x`, `cdc_acm`), the
plugin drives the CH340, CP210x and CDC-ACM (ESP32-C3/S3/C6 native USB)
chips itself over usbfs, so those boards work anyway. PL2303 and FTDI
adapters only work on a kernel that has their drivers.

Everything uses the Python standard library: no pyserial, libusb, pcscd or
pyscard, so the same tree runs on any printer's Python without building
native modules.

## Tag formats

| Format | Tag | Readers | Notes |
|--------|-----|---------|-------|
| [OpenPrintTag](https://specs.openprinttag.org) (Prusa) | ICODE SLIX2 (ISO 15693) | ACR1552U for now | CBOR. Remaining weight from the aux region. |
| [OpenSpool](https://openspool.io) | NTAG21x | all | JSON NDEF record. |
| [OpenTag3D](https://opentag3d.info) | NTAG21x / ISO 15693 | all | Spec 2.x, and the older 0.012 layout. |
| [TigerTag](https://tigertag.io) | NTAG21x | all | Offline ID database. |
| [SpoolEase](https://spoolease.io) | NTAG21x | all | URL record. |
| Spoolman references | any NDEF tag | all | `web+spoolman:s-<id>` / `.../spool/show/<id>` links, and [nfc2klipper](https://github.com/bofh69/nfc2klipper) `SPOOL:<id>` text. |
| Plain text | any NDEF tag | all | `PLA:FF0000`, `PETG #00FF00`, `PLA Silk;123456;Brand` |
| NDEF on MIFARE Classic, Type 4 (DESFire) | | ACR1552U, PN532 | All of the NDEF formats above. |
| Any other tag | | all | Its UID is still matched against Spoolman spools. |

**MIFARE Classic:** generic NDEF tags on it read through the factory and
MAD/NDEF keys; the factory formats of Bambu, Creality, Snapmaker and Qidi
are not decoded. `mifare_keys` adds keys of your own.

## Install

valve-tag installs on Qidi printers running Valve Oil:

### Qidi (Valve Oil)

On a Qidi printer running [Valve Oil](https://github.com/thelegendtubaguy/Valve-Oil)
(Max 3, Max 4, Plus 4, ...), valve-tag drives the printer's external
spool: a scan of a tagged spool writes the external spool slot - the filament
ID and color the stock touchscreen's Load flow uses - binds the Spoolman
spool, and updates lane_data for slicers and screens.

* Works with an ACS ACR1552U USB reader on the printer's USB port (no
  pcscd needed; the reader is driven over usbfs, see [Readers](#readers)).
* The QIDI filament ID comes from the spool's `qidi_filament_id` extra
  field in Spoolman, else from the `filament_db` catalog: the entry for
  the spool's vendor and material, else the catalog's Generic entry for
  the material (decorations like "PLA SILK" fold to their base). When nothing
  matches, the scan warns and slot 16 keeps its filament. On Valve Oil
  26.12.14.1+ the shipped `qidi_user.cfg` points `filament_db` at VO's
  own filament library, so the resolver reads what the touchscreen
  reads; manage non-stock materials on the Valve Oil Filaments page
  (the resolver re-reads the library at the next Klipper restart, so a
  material added mid-session is picked up then).
* Unloading auto-clears: when the printer is idle and the toolhead
  filament sensor sees the spool leave, the slot binding and the active
  spool clear (the preset stays), so usage is not booked against a
  spool that is gone. The same watcher flags a preset changed in the
  QIDI UI without a tag.
* `NFC_CLEAR` de-registers the loaded spool at any time: the slot
  binding and the active spool clear, the preset stays. Run it when you
  swap to a spool you have not tagged, or to force the binding off
  before the sensor would. Tapping the next tagged spool rebinds by
  itself.

Install: as the user Klipper runs as, clone this repository (published
publicly at the fork's first release) and run the installer from it:

```sh
cd ~ && git clone <repository URL> valve-tag
cd valve-tag && ./install.sh
```

No git on the printer? Untar a release archive in its place (the
installer needs no git; only `qidi/update.sh` does) and run the same
`./install.sh`.

Uninstall is the same shape: `cd ~/valve-tag && ./uninstall.sh`.

It links the Klipper module, includes `valvetag.cfg` and your
settings from `qidi/qidi_user.cfg`, adds the udev rule and the plugdev
group, registers the Moonraker update entry, and restarts Klipper and
Moonraker. The update entry ships **disabled**: QIDI's Moonraker build
strips the update API, so updates are a `git pull` in the clone plus a
Klipper restart (see `qidi/update.sh` below). Everything the installer
does is re-applied at boot by a systemd unit, so a QIDI firmware update
that wipes `printer.cfg` self-heals before Klipper starts. A second
pair of units watches Valve Oil's klipper tree: when VO's auto-update
replaces the tree and wipes the module link, the reconcile re-runs
seconds later, and a klippy the update halted over the missing link is
restarted once Moonraker confirms no print is live.

Tag writing (`NFC_WRITE`) works here too; see [Commands](#commands).

`./uninstall.sh` (or `qidi/uninstall.sh`) removes the module, the config entries, the udev rule,
the update entry and the tree-watch units. The clone stays (your
`qidi_user.cfg` with it).

### Updates

Valve Oil's auto-update replaces the klipper tree, never the clone; the
tree-watch units re-run the reconcile seconds after it wipes the module
link and restart klippy if the update halted it while no print is live.
Update valve-tag itself by pulling the clone and re-running the
installer (your settings in `qidi_user.cfg` stay as they are):

```sh
cd ~/valve-tag && ./qidi/update.sh
```

That is a `git pull` plus `./install.sh` (idempotent, and it restarts
Klipper only when idle). Without git on the printer, untar a fresh
release archive over the clone instead.

## The name

The plugin has carried three names: `ff_nfc` (its original), then
`lanetag_klipper` (lanetag-klipper v0.12.0), now `valvetag` (this fork).
The `NFC_*` commands, your settings and the slots' spools stay as they
are across all three.

A printer on an older name moves over when this fork installs: the
installer and its boot-time reconcile rewrite the old `[include]` lines,
relink the extras module and the config files, replace the rendered
Moonraker entry and the udev rule, and retire the old reconcile unit.
Each changed file keeps a copy as `<file>.before-valvetag`; the
in-plugin migration (about 10 seconds after Klipper is ready, never
while printing) renames anything the shell pass missed, backs its
changes up the same way, and restarts Klipper.

A `[ff_nfc]` or `[lanetag_klipper]` section the move missed still works:
its settings apply to `[valvetag]`, and the plugin's log says so.
`NFC_STATUS` says when the move couldn't finish. The tag keys valve-tag
writes to `lane_data` stay `lanetag_uid` and `lanetag_name` (the wire
format did not change with the rename; the `ff_nfc_uid` and `ff_nfc_name`
keys older installs wrote are read and replaced in place).

## Configuration

[`valvetag.cfg`](valvetag.cfg) lists every option. Plugin
updates replace that file, so put your settings in a section of your own in
`qidi/qidi_user.cfg` (the installer links it into `printer_data/config`;
your settings survive updates):

```ini
[valvetag]
prompt_timeout: 90
spoolman_auto_create: True
```

Klipper merges both `[valvetag]` sections, and yours wins.

## Using it

1. Hold a tag to the reader. On
   a printer with several slots or lanes, a prompt appears in Mainsail or
   Fluidd, showing the filament and one button per slot;
   empty slots are highlighted.
2. Tap a slot, **or insert the filament into an empty slot** within the
   prompt timeout.
3. The slot gets the spool: material and color, and the Spoolman spool when
   there is one. On the qidi platform, slot 16 carries the spool's QIDI
   filament ID and color for the touchscreen, and Valve Oil's
   `VO_SPOOLMAN_SLOT` makes it the active spool.

Tags are ignored while printing unless
`scan_while_printing: True`. With it on, a tap mid-print rebinds only
when the filament was actually swapped: the toolhead sensor must have
seen it leave since the current spool was bound (an unload or runout),
or be empty right now. Tapping the bound spool again is a harmless
refresh; a stray tap of another spool warns and leaves the binding
alone, so grams keep going to the spool that is in the printer.

### Scan feedback

After each scan the plugin runs your feedback G-code: `scan_gcode` for a
good read, `scan_error_gcode` for a failed one (the tag left the reader too
soon, has no filament data, or was ignored while printing). For example, a
macro that flashes the case light or plays a sound through Valve Oil's own
speaker controls.

### With Spoolman

When Moonraker has a `[spoolman]` section:

* A tag that names a spool (a Spoolman label or link,
  nfc2klipper `SPOOL:`, OpenSpool `spool_id`) selects that spool.
* Otherwise the tag's UID is looked up in the spools' `card_uids` field,
  in Spoolman's own tag list (Spoolman 0.27 and later) or in nfc2klipper's
  `nfc_id` field.
* Then, with `spoolman_match_filament: True` (the default), a tag with
  filament data matches the spool whose filament has the tag's vendor,
  material and exact color - if there is only one. This finds a spool
  added by hand, or a second tag of the same spool; the tag's UID is then
  recorded on it (see `bind_card_uid`).
* An unknown tag that carries filament data can be added with the prompt's
  **Add to Spoolman** button, or automatically with
  `spoolman_auto_create: True`.
* With `bind_card_uid: True` (the default), assigning a spool records the
  tag's UID on it, so the same tag is recognized next time even if it has no
  data of its own.

On the qidi platform the assignment writes slot 16 and, through Valve Oil's
`VO_SPOOLMAN_SLOT`, makes the spool the active one, so Spoolman tracks the
printer's usage against it. On other Klipper printers the spool becomes
Moonraker's active spool; with AFC lanes it goes to the lane with
`SET_SPOOL_ID`, and each lane tracks its own spool.

Without Spoolman, only the tag's material and color are used.

### Lane data for OrcaSlicer

Moonraker's `lane_data` (which OrcaSlicer reads) has one
writer per printer, as the
[lane-status-spec](https://github.com/prestonbrown/lane-status-spec) sets
out: the module that owns the slots. valve-tag is a tag reader, so by default
(`lane_data: auto`) it hands the spool to that writer and leaves the entry
alone:

| Printer | Writes `lane_data` | valve-tag hands the spool over with |
|---|---|---|
| Qidi on Valve Oil | valve-tag (slot 1) | writes it itself |
| Other Klipper with AFC | AFC | `SET_SPOOL_ID` |
| Other Klipper, one toolhead | nobody: valve-tag | |

`NFC_STATUS` names the writer. `lane_data: always` writes the entry after
every assignment anyway; `lane_data: off` never does.

Where valve-tag writes the entry, it adds the spool's details to it:
material, color, Spoolman `spool_id`, name, vendor and nozzle and bed
temperatures. A Spoolman spool whose filament has an `orca_filament_id`
extra field (OrcaSlicer's `OF...` id, as spoolman-lane-sync uses it) also
gives `filament_id`, so OrcaSlicer picks that exact filament preset instead
of a generic one. Numeric preset codes there are skipped. The entry
is found by its `lane` field. Entries written by older installs under the
`ff_nfc` key names are taken over in place.

### Tag reader status for UIs (`lane_tags valvetag`)

valve-tag publishes the Klipper object `lane_tags valvetag`, the tag reader part
of the [lane-status-spec](https://github.com/prestonbrown/lane-status-spec)
(section 2.4) for a reader that isn't the lane module itself. A UI can show
whether the reader answers and offer the lanes for a scanned tag:

```json
{"spec_version": "0.1", "version": "<plugin version>",
 "tags": {"readers": {"valvetag": {"type": "pn532", "alive": true, "lanes": [],
                                 "port": "/dev/ttyUSB0"}},
          "lanes": {},
          "pending": {"uid": "04A1B2C3D4E5F6",
                      "spool": {"tracker": "spoolman", "id": "12"}}},
 "assign": "NFC_ASSIGN", "cancel": "NFC_CANCEL"}
```

* `type` is the reader chip: `pn532`, `rc522`, `pn5180`, or `ccid` for a
  PC/SC reader such as the ACR122U; `null` until a reader was found.
* valve-tag's reader is one shared reader that tags are held up to, so it
  serves no lane and `tags.lanes` stays empty. (`lane_tags` is the
  object prefix the lane-status-spec sets for reader objects, not a
  leftover from the old name.)
* `pending` is the scan waiting for a lane: its tag UID (
  label) and Spoolman spool (`null` without one), or `null`.
* `assign` with `LANE=` settles it, `cancel` dismisses it.

<a id="usb-bridge-for-pn532-rc522-and-pn5180"></a>

## LaneTag Bridge for PN532, RC522 and PN5180

LaneTag Bridge ([lanetag-bridge](https://github.com/DIEHARDave/lanetag-bridge))
is an RFID/NFC to USB bridge: firmware for an ESP32 or Seeed XIAO (SAMD21,
RP2350) board that puts a PN532, an RC522 or a PN5180 on the printer's
USB port. The printer sees **a PN532 on a USB serial port** whichever chip is
fitted, so valve-tag uses its PN532 driver for all three. There is nothing to
configure here: `reader: auto` (the default) finds the bridge, as does
`reader: pn532`.

- **PN532**: the bridge passes commands through to the chip.
- **RC522 / PN5180**: the bridge emulates a PN532 for ISO 14443A tags: NTAG,
  MIFARE Classic (generic NDEF reads; the factory vendor formats do not)
  and Type 4.
- **Boards**: ESP32-C3, S2, S3 and C6 show up as a USB CDC-ACM port
  (`/dev/ttyACM0`; on kernels without the driver, over usbfs). Classic ESP32
  boards use their CP210x or CH340 chip. The bridge also runs on the Seeed
  XIAO SAMD21 and XIAO RP2350; valve-tag does not probe Seeed's USB vendor ID,
  so name the port for those (`device: /dev/ttyACM0`).

The bridge also reads ISO 15693 tags (OpenPrintTag) on a PN5180 through
commands of its own, but valve-tag does not use them yet. Wiring, pins and
flashing are in the bridge's README.

**Status:** the bridge project's own testing covers a PN532 on I2C
through an ESP32-C3 (read on a Qidi AD5X, with an OpenSpool NTAG216
decoded through it); the RC522 and PN5180 through the bridge have not
been run on hardware yet.

(The thin SPI bridge protocol in [docs/pn5180-bridge.md](docs/pn5180-bridge.md),
where valve-tag's own PN5180 and RC522 drivers do the chip work, has no
firmware. LaneTag Bridge covers the same chips.)

## Commands

| Command | |
|---------|--|
| `NFC_STATUS` | Reader state, the last tag and enabled formats. |
| `NFC_ASSIGN SLOT=<n>` or `LANE=<lane>` | Assign the scanned spool to a slot (the prompt's buttons run this). `LANE=` takes the lane name the printer's lane module uses (`lane2`, an AFC lane), as `lane_tags valvetag` asks. |
| `NFC_CANCEL` | Close the prompt. |
| `NFC_CLEAR` | De-register the loaded spool: clears the slot binding and the active spool (the preset stays). |
| `NFC_PROMPT` | Show the prompt for the last tag again. |
| `NFC_CREATE_SPOOL` | Add the scanned filament to Spoolman. |
| `NFC_DUMP [RAW=1]` | Everything read from the last tag; `RAW=1` adds a memory dump. |
| `NFC_RESCAN` | Read the tag on the reader again. |
| `NFC_TEST_SCAN TEXT=PLA:FF0000` / `SPOOL=<id>` / `UID=<hex>` | Simulate a scan, to try the prompt and Spoolman flow without a reader. |
| `NFC_ENABLE` / `NFC_DISABLE` | Resume or ignore scans. |
| `NFC_WRITE SPOOL=<id>` / `MATERIAL= COLOR= BRAND= NAME= [NOZZLE_TEMP= BED_TEMP= WEIGHT=]` `[FORMAT=auto\|openspool\|openprinttag] [TIMEOUT=60]` | Write a Spoolman spool, or the given filament, to the next tag on the reader. NTAG gets OpenSpool; an ISO 15693 tag (ICODE SLIX2) gets OpenPrintTag unless `FORMAT=openspool`. Only blank, OpenSpool, OpenPrintTag and Spoolman tags are overwritten; MIFARE Classic and Type 4 tags, locked and unformatted tags are refused, and the write waits for another tag. |
| `NFC_WRITE_CANCEL` | Stop waiting for a tag to write. |

`printer.valvetag` reports `state`, `reader`, `error`, `pending`
and the `last` scan (UID, format, material, color, spool ID) for macros and
other clients.
`write` follows the last `NFC_WRITE`: `state` (`waiting`, `done`,
`failed`), `title`, `format`, `spool`, `timeout`, `message`, and once done,
`written` (`OpenSpool` or `OpenPrintTag`).

OpenPrintTag needs an ISO 15693 reader (ACR1552U for now). The PN532 and
ACR122U only see NTAGs, so they write OpenSpool.

## Testing a reader without Klipper

[`tools/nfc_scan.py`](tools/nfc_scan.py) lists USB devices, reads tags and
prints what it finds. Stop the plugin from holding the reader first, for
example with `NFC_DISABLE`, or run it before enabling the plugin:

```sh
# over SSH, as the user Klipper runs as
python3 <clone>/tools/nfc_scan.py --list
python3 <clone>/tools/nfc_scan.py --raw
```

## Troubleshooting

* `NFC_STATUS` is the first stop: it names the reader state, the last
  scan, and who writes `lane_data`.
* Reader not found: use the printer's front USB port, and make sure
  `pcscd` is not running - it claims PC/SC readers before valve-tag can
  (`sudo systemctl disable --now pcscd.socket pcscd.service`).
* Permission denied opening the reader: the udev rule hands it to the
  `plugdev` group, and a fresh group membership needs a reboot; the
  installer says when it added one.
* Everything the plugin logs lands in `klippy.log` under `valvetag:`.
* A Valve Oil update that halts Klipper over a missing module heals by
  itself through the tree watcher; `systemctl status
  valvetag-vo-update-watch.path` shows it is watching.

## Reporting a tag

If a tag isn't recognized, scan it and run `NFC_DUMP RAW=1` (or
`tools/nfc_scan.py --raw --json`). Then open an issue in this
repository with the output and what the spool is. Remove anything private
first.

## Development

```sh
uv sync
make check
```

The gate runs ruff format and lint over the non-exempt files, basedpyright,
and pytest. The reader tests need a POSIX system (`fcntl`,
`termios`): Linux or macOS, or WSL on Windows. Keep the code compatible
with Python 3.8, the oldest interpreter the tree documents.

Firmware specifics live in `python/valvetag/platforms/`: `klipper.py` (the
generic base) and `qidi.py` (the Valve Oil external spool) read and set the
slots and pick the lane_data writer. Everything else
is shared. `qidi/valvetag.py` is the qidi entry point (linked into
the running Klipper's extras by `qidi/reconcile.sh`), which also carries
the installer family (`qidi/install.sh`, `reconcile.sh`, `update.sh`,
`uninstall.sh`).
`python/valvetag/names.py` has the names, and `UPSTREAM.md` documents which
files stay byte-identical to upstream for cherry-picks — `tools/upstream_pick.py`
applies an upstream commit through that rewrite map.

One operator tool lives in `tools/` as well: `nfc_scan.py` benches a
reader without Klipper. (A former companion, the Spoolman-to-QIDI
catalog patcher, is gone: Valve Oil 26.12.14.1's filament library
replaced QIDI's catalog files as the source the touchscreen reads, so
manage non-stock materials on the Valve Oil Filaments page and point
`filament_db` at the library file instead.)

## Credits

* [lanetag-klipper](https://github.com/DIEHARDave/lanetag-klipper) by
  DIEHARDave. valve-tag is a hard fork of it; the reader drivers, tag
  decoders and the Spoolman flow carry its lineage.
* [OpenRFID](https://github.com/suchmememanyskill/OpenRFID) (GPL-3.0). The
  TigerTag decoder and the bundled TigerTag ID database are adapted from it.
* [OpenPrintTag](https://github.com/prusa3d/OpenPrintTag) by Prusa Research.
  The test vectors in `tests/vectors/openprinttag` are MIT licensed; see the
  LICENSE file there.
* [Spoolman](https://github.com/Donkie/Spoolman) by Donkie.
* [nfc2klipper](https://github.com/bofh69/nfc2klipper) and
  [klipper-nfc-daemon](https://github.com/DIEHARDave/klipper-nfc-daemon) for
  the Spoolman conventions and the scan-then-pick-a-slot flow.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
