<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo/valvetag-logo-dark.svg">
  <img alt="valve-tag" src="docs/logo/valvetag-logo.svg" width="520">
</picture>

# valve-tag

> [!IMPORTANT]
> No longer maintained. Valve Oil's built-in USB tag reader replaces valve-tag. It shipped with
> [Valve Oil v26.12.22.1](https://github.com/thelegendtubaguy/Valve-Oil/releases/tag/v26.12.22.1).
> To switch, run `./uninstall.sh` first, since two programs can't use one reader at once, then
> plug the reader in and follow Valve Oil's
> [USB tag reader](https://github.com/thelegendtubaguy/Valve-Oil/blob/v26.12.22.1/docs/usb-tag-reader.md)
> doc.

NFC/RFID filament tags for Qidi printers running
[Valve Oil](https://github.com/thelegendtubaguy/Valve-Oil) firmware: hold a tagged
spool to a USB reader on the printer, and the external spool (slot 16) takes the
spool's material, color and Spoolman binding. Built and tested on a Qidi Max 4, and a
hard fork of [lanetag-klipper](https://github.com/DIEHARDave/lanetag-klipper).
Installs on the old `ff_nfc` or `lanetag_klipper` names move over by themselves
(the installer rewrites includes, links and the Moonraker entry).

## Readers

The ACR1552U, hardware-tested here on a Max 4 running Valve Oil, plugs into a printer
USB port and reads ISO 14443A and ISO 15693 tags; OpenPrintTag (ISO 15693) needs it.
The ACR122U, other PC/SC readers, a PN532 in HSU mode on a USB-serial adapter, and
the LaneTag Bridge firmware are also supported, but untested on hardware here. The
mid-print swap gate and the update watcher below ship unit-tested only.

## Tag formats

The decoders cover OpenSpool (NTAG21x), OpenPrintTag (Prusa, ISO 15693), OpenTag3D,
TigerTag, SpoolEase, Spoolman reference links, plain text (`PLA:FF0000`; the format
`NFC_TEST_SCAN TEXT=` simulates), NDEF on MIFARE Classic and Type 4 (DESFire), and the
factory formats of Bambu Lab, Creality, Snapmaker, Qidi, Anycubic and Elegoo spools.
Blank tags: NTAG21x (OpenSpool, OpenTag3D, TigerTag, SpoolEase), ISO 15693 (OpenPrintTag).

MIFARE Classic reads go through the factory and MAD/NDEF keys plus each vendor's
published key (`mifare_keys` adds extra keys of your own; `bambu_key`, `creality_key`,
`creality_aes_key` and `snapmaker_key` override the built-in ones, and a wrong key is
reported at startup). `disabled_formats` turns decoders off by name. All decoders are
unit-tested against their specs; the Snapmaker keyset path through the ACR1552U has also
run end to end here, and the other vendor formats are bench-untested (no factory tags on
hand) but pin the layouts those projects publish.

## Install

On a Qidi printer running Valve Oil, as the user Klipper runs as, from a clone of this
repository (the installer refuses root, needs python3 and an existing `printer.cfg`):

```sh
cd ~ && git clone https://github.com/brandonblock/valve-tag.git valve-tag
cd valve-tag && ./install.sh
```

`install.sh` links the plugin into the Klipper tree and the config files into
`printer_data/config`, adds the include lines to `printer.cfg` (backing it up before
each write), registers the Moonraker update entry, installs a udev rule handing
readers to the `plugdev` group, and enables the boot-time reconcile unit and the
tree watcher. It is idempotent; run it again any time.

If the installer prints that it added the Klipper user to `plugdev`, reboot before the first
scan: the reader stays closed to Klipper until the membership takes effect at the next login.

Settings go in a `[valvetag]` section of `qidi/qidi_user.cfg` in the clone; the installer
links it into `printer_data/config` as `qidi_user.cfg`, so both paths are the same file.
`valvetag.cfg` documents every option and is replaced by installer updates, so your
values live in the user file.

Uninstall is `./uninstall.sh`: it removes the units, the links and git exclude, the
include lines from `printer.cfg` (backed up first), the Moonraker entry and both udev
rules, then restarts services. The clone stays, with your `qidi_user.cfg` in it.

Updates are `qidi/update.sh`, a `git pull` plus `install.sh`; your settings survive it.
Qidi's Moonraker build ships update_manager unloaded, so the Moonraker entry ships
disabled and this script is the update path. Without git, untar a release archive in
place of the clone (`~/valve-tag`) and run the same `./install.sh`; the installer needs no git.

First use:
1. Plug the reader into a USB port on the printer.
2. Run `NFC_STATUS` in the console and check it reports the reader.
3. Hold a tagged spool to the reader to load the external spool.

## Tap-to-load

A worker thread polls the reader every `poll_interval` and decodes the tag it finds. With
one slot the scan assigns directly; with more, an `action:prompt` shows one button per slot
(empty slots styled `primary`). While the prompt is open the plugin also checks every second
whether the filament went into an empty slot, and putting it there assigns the scan to that
slot and closes the prompt. A tag pulled off too soon warns and does not set a slot, and
`scan_gcode` / `scan_error_gcode` run after good or failed reads.

## Slot 16 on Valve Oil

An assignment writes the preset the stock touchscreen's Load flow follows:
`SAVE_VARIABLE VARIABLE=filament_slot16` with the filament ID, plus `color_slot16`
when the scan has a color. It binds the Spoolman spool through `VO_SPOOLMAN_SLOT
SLOT=16 SPOOL=<id>` when the printer runs `vo_spoolman`, else through Moonraker's
active spool, and `bind_card_uid` records the tag UID in the background.

A scan with no Qidi filament ID warns, slot 16 keeps its filament, and the binding
still happens. The Qidi filament ID comes from the spool's `qidi_filament_id` extra
field in Spoolman, else from the `filament_db` catalog: the entry matching the
spool's material and vendor, else GENERIC for the material (decorated names fold to
their base).

The catalog is re-read on mtime change; on Valve Oil 26.12.14.1+ the shipped
`qidi_user.cfg` points it at Valve Oil's own library, the file the touchscreen
reads.

## Unload auto-clear

The reader thread runs a lifecycle check every 2 s. When the printer is idle and a
spool is assigned, a filament-presence drop clears the assignment ("filament
unloaded; the spool assignment was cleared"): it runs `VO_SPOOLMAN_SLOT SLOT=16
SPOOL=0` and nulls Moonraker's active spool; the slot 16 preset stays.

The clear also works across a restart: the slot 16 binding persists in `save_variables`,
so the watcher re-arms when `vo_spoolman` is present, `enable_box` is not 1 and
`vo_spoolman_spools.slot16` exists, and two consecutive empty sensor reads then
report the unload that happened while Klipper was down. The same watcher flags a preset
this plugin did not write (the touchscreen's own filament change): the console says the
preset changed outside valve-tag, and the spool assignment clears the same way.

## Mid-print swap gate

With `scan_while_printing` False (the code default; the shipped `qidi_user.cfg` sets
True), scans during printing or pause are ignored. With it True, a mid-print tap
rebinds only when nothing is bound yet, the tapped spool is the bound one (a
refresh), or the platform saw a swap since the bind: the toolhead sensor read empty
during a print or pause since the bind (idle empties do not count; empty right now
does).

The generic `klipper` platform has no sensor hook and allows rebinds unconditionally.

## Update watcher

Two systemd units watch Valve Oil's Klipper tree: a path unit on `KLIPPER_DIR`, its `klippy`
directory and `klippy/extras`, and a oneshot that debounces 3 s and runs `qidi/update-watch.sh`.

The oneshot re-runs `qidi/reconcile.sh` when the `klippy/extras/valvetag.py` link is missing
or points elsewhere. If the update halted klippy, it restarts `klipper.service` only when
nothing is printing; a live print or an unreachable Moonraker leaves the restart for the next
pass. A boot-time unit runs the same reconcile before Klipper starts, so a Qidi firmware
update that wipes `printer.cfg` or the extras link is repaired before Klipper needs them.

## With Spoolman

A scan resolves a spool in this order: the tag's spool ID (only 0 < id < 10^7 counts; larger
IDs are not Spoolman's), the tag's UID against the spools' `card_uids`, a filament match when
exactly one spool's filament matches, and auto-create under `spoolman_auto_create`
(`spoolman_match_filament`, True by default, gates the match). A scan right after klippy
starts may wait up to 30 s for Spoolman.

## Lane data

After each assignment valve-tag writes Moonraker's `lane_data` entry, which
OrcaSlicer and dashboard tools read: material, color, Spoolman spool id, name,
vendor, nozzle and bed temperatures, and the OrcaSlicer preset id when the spool's
filament carries an `orca_filament_id` extra. On the qidi platform valve-tag is
the writer; `lane_data: auto` (the default) hands the spool to another writer where
one exists (AFC lanes take `SET_SPOOL_ID`), and `always` / `off` force it either way.

## Commands

| Command | What it does |
|---------|--------------|
| `NFC_STATUS` | Reader state, the last scanned tag, the pending scan, and the enabled formats. |
| `NFC_ASSIGN SLOT=<n>` or `LANE=<lane>` | Assign the scanned spool to a slot (the prompt's buttons run this). |
| `NFC_CANCEL` | Dismiss the slot prompt. |
| `NFC_CLEAR` | De-register the loaded spool: clears the slot binding and the active spool (the preset stays). |
| `NFC_PROMPT` | Show the slot prompt for the last scanned tag again. |
| `NFC_CREATE_SPOOL` | Add the scanned tag's filament to Spoolman. |
| `NFC_DUMP RAW=1` | Print everything read from the last tag; `RAW=1` adds a memory dump. |
| `NFC_RESCAN` | Read the tag on the reader again. |
| `NFC_TEST_SCAN TEXT=PLA:FF0000` / `SPOOL=<id>` / `UID=<hex>` | Simulate a scan without a reader. |
| `NFC_WRITE SPOOL=<id>` or `MATERIAL= COLOR= BRAND= NAME=` with optional `NOZZLE_TEMP=`, `BED_TEMP=`, `WEIGHT=`, `FORMAT=auto\|openspool\|openprinttag`, `TIMEOUT=<s>` | Write a spool or filament to the next tag on the reader. Needs a connected reader; `TIMEOUT` defaults to 60 s and clamps to 5-600; a tag already on the reader is written at once. |
| `NFC_WRITE_CANCEL` | Stop waiting for a tag to write. |
| `NFC_ENABLE` / `NFC_DISABLE` | Resume handling scanned tags / ignore them until `NFC_ENABLE`. |

`printer.valvetag` reports `enabled`, `reader`, `state`, `error`, `pending`, `last`
(UID, tag kind, format, title, material, color, spool_id, time) and `write`
(`state`, waiting/done/failed; plus `title`, `format`, `spool`, `timeout`,
`message`, `written`).

## Troubleshooting

* Start with `NFC_STATUS` (see Commands).
* Reader not found: `pcscd` claims PC/SC readers first; stop it with
  `sudo systemctl disable --now pcscd.socket pcscd.service`.
* Permission denied opening the reader: reboot, so the `plugdev` membership the installer
  added takes effect (Install above).
* A Valve Oil update that halts Klipper over a missing module is repaired by the watcher
  (Update watcher above); check `systemctl status valvetag-vo-update-watch.path`.

## Credits

* [lanetag-klipper](https://github.com/DIEHARDave/lanetag-klipper) by DIEHARDave;
  upstream lands only as cherry-picks (`tools/upstream_pick.py`, see `UPSTREAM.md`).
* [Valve Oil](https://github.com/thelegendtubaguy/Valve-Oil) by thelegendtubaguy.
  The platform this fork targets: the slot-16 external spool handling,
  `vo_spoolman`, and the filament library the resolver reads.
* [OpenRFID](https://github.com/suchmememanyskill/OpenRFID) (GPL-3.0): the TigerTag
  decoder and bundled ID database are adapted from it.
* [OpenPrintTag](https://github.com/prusa3d/OpenPrintTag) by Prusa Research (test
  vectors in `tests/vectors/openprinttag` are MIT).
* [Spoolman](https://github.com/Donkie/Spoolman) by Donkie.
* [nfc2klipper](https://github.com/bofh69/nfc2klipper) and
  [klipper-nfc-daemon](https://github.com/DIEHARDave/klipper-nfc-daemon) for the
  Spoolman conventions.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
