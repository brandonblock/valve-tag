<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo/lanetag-nfc-logo-dark.svg">
  <img alt="LaneTag for Klipper" src="docs/logo/lanetag-nfc-logo.svg" width="520">
</picture>

# LaneTag for Klipper (lanetag-klipper)

**Formerly lanetag-nfc / LaneTag USB / FF_NFC.** From v0.12.0 the plugin's
own name is `lanetag_klipper` too: the `[lanetag_klipper]` section, Klipper
object and plugin name (up to v0.11 all `ff_nfc`). Updated printers move
over by themselves; see
[Renamed to lanetag_klipper](#renamed-to-lanetag_klipper-v0120). The `NFC_*`
commands are unchanged. Part of the LaneTag family: this plugin runs on
the printer with a USB reader; [LaneTag Station Wi-Fi](https://github.com/DIEHARDave/LaneTag)
is the ESP32 Wi-Fi reader, which also works with it but isn't needed.

> **Parts:** the printers, boards, readers and other gear that go with this project are listed at [projects.die-hard.net/gear](https://projects.die-hard.net/gear) (Amazon affiliate links).

NFC/RFID filament tags and **Spoolman QR labels** for Klipper printers,
as one plugin:

* **Qidi printers on [Valve Oil](#qidi-valve-oil)** (Max 3, Max 4, Plus4,
  ...): the external spool, slot 16 of the QIDI Box model, via the `qidi`
  platform. This is the platform this fork is built and tested for.
* **Any other Klipper printer with Moonraker** (Sovol, Voron, RatRig, ...):
  one toolhead, or the lanes of the
  [AFC-Klipper-Add-On](https://github.com/AFCProject/AFC-Klipper-Add-On).
  See [Other Klipper printers](#other-klipper-printers).

There are two ways to tell the printer which spool you are loading:

* **NFC tag:** hold a tagged spool to a USB reader plugged into the printer,
  or to a [network reader](#network-readers).
* **Spoolman QR label:** hold the spool's printed Spoolman label up to the
  printer's own camera. No extra hardware is needed. See
  [Spoolman QR labels](#spoolman-qr-labels).

Either way, the spool's material and color go to the loaded slot, and with
Spoolman set up the slot also gets the Spoolman spool. On a printer with
several slots or lanes, a prompt asks where the spool goes; with one
toolhead, a scan assigns directly.

```
NFC tag  ──► decode (Bambu, Creality, OpenSpool, OpenPrintTag, ...) ─┐
QR label ──► camera ──► decode (Spoolman label, OpenSpool, text) ────┤
                                                                     ▼
         look up in Spoolman (spool ID from the tag or label, or the tag's UID)
         ──► one slot: assigned directly; several: prompt or insert filament
         ──► Qidi on Valve Oil: SAVE_VARIABLE slot 16 + VO_SPOOLMAN_SLOT
             other Klipper:  active spool (+ SET_SPOOL_ID on AFC lanes)
```

> **Status:** tested end to end on a **Qidi Max 4 running Valve Oil** with
> the **ACR1552U** reader: MIFARE Classic tags (Bambu, Snapmaker and Qidi
> formats) read, decoded and bound to Spoolman spools, slot 16 written,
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
| **[LaneTag Bridge](https://github.com/DIEHARDave/lanetag-bridge)** (lanetag-bridge) | USB: an ESP32 or XIAO SAMD21/RP2350 board with a PN532 (I2C or UART), an RC522 or a PN5180 (both SPI), which LaneTag for Klipper sees as a PN532 | ISO 14443A | One small board for any of the three chips; no setting needed (`reader: auto` or `pn532`). Tested with a PN532 on an ESP32-C3; RC522 and PN5180 untested on hardware. See [LaneTag Bridge](#usb-bridge-for-pn532-rc522-and-pn5180). |
| **PN5180** | USB through [LaneTag Bridge](#usb-bridge-for-pn532-rc522-and-pn5180) | ISO 14443A (ISO 15693 not yet through the bridge) | The PN5180 has no USB of its own. Through the bridge it reads like a PN532; LaneTag for Klipper does not use the bridge's ISO 15693 commands yet, so OpenPrintTag needs an ACR1552U or LaneTag Station Wi-Fi for now. |
| **RC522** (MFRC522) | USB through [LaneTag Bridge](#usb-bridge-for-pn532-rc522-and-pn5180) | ISO 14443A | SPI only, so it needs the bridge. Power it from 3.3 V. Cannot read ISO 15693 (OpenPrintTag). |
| **[LaneTag Station Wi-Fi](https://github.com/DIEHARDave/LaneTag)** | Wi-Fi: an ESP32 with a PN532 (I2C or HSU), an RC522 (SPI) or a PN5180 (SPI) | ISO 14443A; also ISO 15693 with a PN5180 | A reader anywhere on the network, for one or several printers. No LaneTag Bridge needed: the ESP32 drives the RC522 and PN5180 itself. See [Network readers](#network-readers). |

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
| [OpenPrintTag](https://specs.openprinttag.org) (Prusa) | ICODE SLIX2 (ISO 15693) | ACR1552U, PN5180 (USB or LaneTag Station Wi-Fi) | CBOR. Remaining weight from the aux region. |
| [OpenSpool](https://openspool.io) | NTAG21x | all | JSON NDEF record. |
| [OpenTag3D](https://opentag3d.info) | NTAG21x / ISO 15693 | all | Spec 2.x, and the older 0.012 layout. |
| [TigerTag](https://tigertag.io) | NTAG21x | all | Offline ID database. |
| Bambu Lab | MIFARE Classic 1K | ACR1552U, PN532, PN5180, RC522 | Works out of the box. |
| Creality (CFS) | MIFARE Classic 1K | ACR1552U, PN532, PN5180, RC522 | Works out of the box, encrypted tags included. |
| Snapmaker (U1) | MIFARE Classic 1K | ACR1552U, PN532, PN5180, RC522 | Works out of the box: the key derivation is [published](https://github.com/DnG-Crafts/U1-RFID/blob/main/docs/U1%20Tag%20Protocol.md). The tag's RSA signature is not checked, so re-written tags read too. |
| Anycubic (ACE) | NTAG21x | all | |
| Elegoo | NTAG21x | all | |
| Qidi | MIFARE Classic 1K | ACR1552U, PN532, PN5180, RC522 | |
| [SpoolEase](https://spoolease.io) | NTAG21x | all | URL record. |
| Spoolman references | any NDEF tag | all | `web+spoolman:s-<id>` / `.../spool/show/<id>` links, and [nfc2klipper](https://github.com/bofh69/nfc2klipper) `SPOOL:<id>` text. The same links work as [QR labels](#spoolman-qr-labels). |
| Plain text | any NDEF tag | all | `PLA:FF0000`, `PETG #00FF00`, `PLA Silk;123456;Brand`. Also as QR codes. |
| NDEF on MIFARE Classic, Type 4 (DESFire) | | ACR1552U, PN532 | All of the NDEF formats above. |
| Any other tag | | all | Its UID is still matched against Spoolman spools. |

**Vendor keys:** the Bambu, Creality and Snapmaker keys are built in, from
their public write-ups (the
[Bambu Research Group RFID guide](https://github.com/Bambu-Research-Group/RFID-Tag-Guide),
the Creality CFS RFID research and the
[DnG-Crafts U1 Tag Protocol](https://github.com/DnG-Crafts/U1-RFID/blob/main/docs/U1%20Tag%20Protocol.md)),
so these tags read without any setup. The `bambu_key`, `creality_key`,
`creality_aes_key` and `snapmaker_key` options can override them; an
override is checked against the key's known SHA-256 at startup.

## Install

valve-tag installs on Qidi printers running Valve Oil (below). The generic
Klipper path stays for a non-Qidi Klipper printer; it never touches the
Qidi install.

### Other Klipper printers

For a printer running mainline Klipper and Moonraker, such as a Sovol, a
Voron or a RatRig (KIAUH-style install: `~/klipper`, `~/printer_data`). As
the user Klipper runs as, over SSH:

```sh
cd ~
git clone https://github.com/DIEHARDave/lanetag-klipper.git
~/lanetag-klipper/klipper/install.sh
```

The installer links the Klipper module, adds `[include lanetag_klipper.cfg]` to
`printer.cfg` (above the `SAVE_CONFIG` block; a backup is kept as
`printer.cfg.lanetag_klipper.bak`), installs a udev rule so Klipper can open the
reader, adds the update entry to Fluidd/Mainsail's Software Updates, and
restarts Moonraker and Klipper. Other paths: `PRINTER_DATA=...` and
`KLIPPER_DIR=...` before the command. Then plug in a reader and run
`NFC_STATUS`.

* **One toolhead:** a scan needs no prompt. The tag's Spoolman spool
  becomes the active spool, so Spoolman tracks its usage; a tag that isn't
  in Spoolman clears the active spool (`clear_active_spool: False` keeps
  it). `lane_data` slot 1 gets the spool for OrcaSlicer.
* **With AFC:** a scan asks which lane, or goes to the lane you insert the
  filament into. A Spoolman spool goes to the lane with `SET_SPOOL_ID`, a
  plain tag sets the lane's material and color.
* **Readers:** USB PN532 boards (CH340, CP2102), RC522/PN5180 through the
  [LaneTag Bridge](#usb-bridge-for-pn532-rc522-and-pn5180), and PC/SC readers
  such as the ACR122U. The search never touches a Klipper MCU's port. If
  `pcscd` runs on the printer, it takes the ACR122U first: the installer
  says how to stop it. A new `dialout`/`plugdev` group membership needs a
  reboot.
* **Camera QR labels** use `http://127.0.0.1/webcam/?action=snapshot`
  (crowsnest behind Mainsail or Fluidd); set `qr_snapshot_url` otherwise.

`~/lanetag-klipper/klipper/uninstall.sh` removes it again (in a clone made
before v0.9.1: `~/lanetag-nfc/klipper/uninstall.sh`).

### Qidi (Valve Oil)

On a Qidi printer running [Valve Oil](https://github.com/thelegendtubaguy/Valve-Oil)
(Max 3, Max 4, Plus 4, ...), LaneTag for Klipper drives the printer's external
spool: a scan of a tagged spool writes slot 16 of the QIDI Box - the filament
ID and color the stock touchscreen's Load flow uses - binds the Spoolman
spool, and updates lane_data for slicers and screens.

* Works with an ACS ACR1552U USB reader on the printer's USB port (no
  pcscd needed; the reader is driven over usbfs, see [Readers](#readers)).
* The QIDI filament ID comes from the spool's `qidi_filament_id` extra
  field in Spoolman, else from QIDI's own filament catalog: the entry for
  the spool's vendor and material, else the catalog's Generic entry for the
  material (decorations like "PLA SILK" fold to their base). When nothing
  matches, the scan warns and slot 16 keeps its filament.
* `NFC_CLEAR` de-registers the loaded spool: the slot binding and the
  active spool clear, the preset stays. Unloading alone does not
  de-register (the printer cannot see a QIDI unload), so run `NFC_CLEAR`
  when you swap to a spool you have not tagged. Tapping the next spool
  de-registers the old one too.
* The idle watcher (never while printing) clears an assigned spool when
  filament presence drops, and flags a preset changed in the QIDI UI
  without a tag, so usage is not booked against a spool that is gone.

Install: as the user Klipper runs as,

```sh
cd ~ && git clone https://github.com/DIEHARDave/lanetag-klipper.git
bash ~/lanetag-klipper/qidi/install.sh
```

It links the Klipper module, includes `lanetag_klipper.cfg` and your
settings from `qidi/qidi_user.cfg`, adds the udev rule and the plugdev
group, registers the Moonraker update entry, and restarts Klipper and
Moonraker. The update entry ships **disabled**: QIDI's Moonraker build
strips the update API, so updates are a `git pull` in the clone plus a
Klipper restart (see `qidi/update.sh` below). Everything the installer
does is re-applied at boot by a systemd unit, so a QIDI firmware update
that wipes `printer.cfg` self-heals before Klipper starts.

Tag writing (`NFC_WRITE`) works here too; see [Commands](#commands).

`qidi/uninstall.sh` removes the module, the config entries, the udev rule
and the update entry. The clone stays (your `qidi_user.cfg` with it).

## Renamed to lanetag_klipper (v0.12.0)

Up to v0.11 the plugin's own name was `ff_nfc`: the Klipper section and
object, the plugin folder and the update entry (`[update_manager ff_nfc]`)
were `ff_nfc`, and `ff_nfc.cfg` carried the section. From v0.12.0 all of
these are `lanetag_klipper`. The `NFC_*` commands, your settings and the
slots' spools stay as they are.

An updated printer moves over by itself. The update keeps the old entry
files, so Klipper first starts under the old name. About 10 seconds after
Klipper is ready (not while printing) the plugin renames what the old name
was in, keeps a copy of each file it changes as
`<file>.before-lanetag_klipper`, and restarts Klipper (and Moonraker where
its config changed):

* **Other Klipper printers:** `[include ff_nfc.cfg]` and `[ff_nfc]` in the
  config folder's `.cfg` files, the config link and the module link.
  Running `klipper/install.sh` again does the same.
* **Qidi on Valve Oil:** the installer's `add_includes` rewrites the
  `[include ff_nfc.cfg]` line, and `reconcile.sh` relinks the module and
  config files under the new names at boot or install, before Klipper
  starts.

A `[ff_nfc]` section the move missed still works: its
settings apply to `[lanetag_klipper]`, and the plugin's log says so.
`NFC_STATUS` says when the move couldn't finish. Network readers: the
endpoints answer under `/printer/ff_nfc/...` as well, and LaneTag Station
Wi-Fi and LaneTag OrcaSync find either name from their releases after this
one. The tag keys in `lane_data` are `lanetag_uid` and `lanetag_name`
(`ff_nfc_uid` and `ff_nfc_name` before are read and replaced).

## Configuration

[`lanetag_klipper.cfg`](lanetag_klipper.cfg) lists every option. Plugin
updates replace that file, so put your settings in a section of your own in
`qidi/qidi_user.cfg` (the installer links it into `printer_data/config`;
your settings survive updates):

```ini
[lanetag_klipper]
prompt_timeout: 90
spoolman_auto_create: True
```

Klipper merges both `[lanetag_klipper]` sections, and yours wins. The QR
label options start with `qr_`; see
[Spoolman QR labels](#spoolman-qr-labels).

## Using it

A Snapmaker spool scanned for the first time. It is not
in Spoolman yet, so the prompt offers **Add to Spoolman**:

![NFC prompt for a Snapmaker PLA SnapSpeed tag, with slot buttons and an Add to Spoolman button](docs/images/prompt-new-spool.png)

The same spool after adding it, now matched to Spoolman spool 15:

![NFC prompt for the same tag showing Spoolman spool 15 and the slot buttons](docs/images/prompt-spoolman-spool.png)

1. Hold a tag to the reader (or scan a [QR label](#spoolman-qr-labels)). On
   a printer with several slots or lanes, a prompt appears in Mainsail or
   Fluidd, showing the filament and one button per slot;
   empty slots are highlighted.
2. Tap a slot, **or insert the filament into an empty slot** within the
   prompt timeout.
3. The slot gets the spool: material and color, and the Spoolman spool when
   there is one. On the qidi platform, slot 16 carries the spool's QIDI
   filament ID and color for the touchscreen, and Valve Oil's
   `VO_SPOOLMAN_SLOT` makes it the active spool.

Tags are ignored, and QR scanning is off, while printing unless
`scan_while_printing: True`.

### Beeps

A speaker beep after each scan: a short high beep when the tag was read, a
longer low one when it left the reader too soon or has no filament data (or
was ignored while printing). `beep: False` turns it off; `scan_gcode` /
`scan_error_gcode` run a macro instead. On Qidi's Valve Oil hardware the
plugin finds none of the speaker drivers it probes, so beeps are silent
there: set `scan_gcode` if you want audible feedback.

### With Spoolman

When Moonraker has a `[spoolman]` section:

* A tag or QR label that names a spool (a Spoolman label or link,
  nfc2klipper `SPOOL:`, OpenSpool `spool_id`) selects that spool.
* Otherwise the tag's UID is looked up in the spools' `card_uids` field,
  in Spoolman's own tag list (Spoolman 0.27 and later) or in nfc2klipper's
  `nfc_id` field.
* Then, with `spoolman_match_filament: True` (the default), a tag with
  filament data matches the spool whose filament has the tag's vendor,
  material and exact color - if there is only one. This finds a Snapmaker
  spool by its second tag, or a spool added by hand; the tag's UID is then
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
out: the module that owns the slots. LaneTag for Klipper is a tag reader, so by default
(`lane_data: auto`) it hands the spool to that writer and leaves the entry
alone:

| Printer | Writes `lane_data` | LaneTag for Klipper hands the spool over with |
|---|---|---|
| Qidi on Valve Oil | LaneTag for Klipper (slot 1) | writes it itself |
| Other Klipper with AFC | AFC | `SET_SPOOL_ID` |
| Other Klipper, one toolhead | nobody: LaneTag for Klipper | |

`NFC_STATUS` names the writer. `lane_data: always` writes the entry after
every assignment anyway; `lane_data: off` never does.

Where LaneTag for Klipper writes the entry, it adds the spool's details to it:
material, color, Spoolman `spool_id`, name, vendor and nozzle and bed
temperatures. A Spoolman spool whose filament has an `orca_filament_id`
extra field (OrcaSlicer's `OF...` id, as spoolman-lane-sync uses it) also
gives `filament_id`, so OrcaSlicer picks that exact filament preset instead
of a generic one. Numbers and Bambu `GF` codes there are skipped. The entry
is found by its `lane` field. Entries written by older installs under other
names (`ff_nfc`, `zmod_nfc` keys) are taken over in place.

### Auto pressure advance per filament

Setup guide for every printer, step by step: [docs/pressure-advance.md](docs/pressure-advance.md).

The Creator 5 (Auto PA) and the Snapmaker U1 (flow calibration) measure
each head's pressure advance before a print and keep the value to
themselves. With `pa_record: True` LaneTag for Klipper keeps every measured
value in Spoolman, on the filament of the spool in that head, in the field
`pa_<key>_<nozzle>` ("PA: <name> <nozzle>"), for example `pa_c5_04` or
`pa_u1_06_hf` (0.6 mm high flow):

```ini
[lanetag_klipper]
pa_record: True
# pa_key: c5          # default: c5, ad5x, u1, t1 (FLSUN T1), else the host name
# pa_name: Creator 5  # shown in Spoolman and LaneTag OrcaSync
# pa_nozzle: 0.6 hf   # default: each head's extruder, else 0.4
```

Values are kept per nozzle: a 0.4 value is never used for a 0.6 nozzle, so
a head with a nozzle that has no value yet counts as missing. The U1
reports each head's nozzle diameter and high-flow type itself; on other
printers the value is `nozzle_diameter` from `[extruder]` (usually 0.4),
so set `pa_nozzle` when you fit another nozzle.

LaneTag OrcaSync reads the key from the printer
(`printer.lanetag_klipper.pressure_advance`) and puts the value into the slot's
filament preset, so the printer's own calibration can stay off. Two
printers of one model each get their own `pa_key`, or share one to share
values. A head without a known spool keeps its value on the printer only
(`pa_t<n>` / `pa_t<n>_spool` in save_variables, where there is one).

* **Creator 5:** the firmware's `SET_PA_ADVANCE ENABLE=1 T0= ... T3=` is
  passed on unchanged; each measured head is recorded (99 = not measured).
  The spool comes from Zmod's AFC panel or from the last tag assigned to
  that head.
* **Snapmaker U1:** `FLOW_CALIBRATE` results ("Got pressure advance") are
  recorded, out-of-range defaults are not. With `pa_apply_on_load: True` a
  head that gets a spool with a stored value uses it: it replaces the
  filament default Snapmaker sets on every load, and `PRINT_START` applies
  it. Turn flow calibration off in the print settings to keep it.

#### Using the stored values: `pa_override`

With `pa_override: True` the printer uses the stored values itself, so the
slicer's filament presets don't matter: a plate keeps its own slots and
colors, and each head still prints with the value of the spool really
loaded. Every `SET_PRESSURE_ADVANCE` the slicer sends gets, in this order:

1. **Auto PA / flow calibration** measured that head in this print: that value.
2. **Spoolman `pa_<key>_<nozzle>`** on the loaded spool's filament: a value the
   printer measured earlier, or one LaneTag OrcaSync pushed from a filament
   preset (a pressure advance you change in an Orca preset goes into the
   selected printer's field when the preset is pushed to Spoolman).
3. Otherwise **the slicer's value**, unchanged.

The console shows each head's choice once per change:

```
PA T1: 0.0333 from Spoolman pa_c5_04 (spool 38 SUNLU PLA+ 2.0 Black); slicer 0.04
PA T2: 0.031 from Auto PA (measured this print)
PA T3: 0.04 from slicer value (spool 12 Elegoo PLA Red has no pa_c5_04)
```

and `NFC_STATUS` lists the last one per head. On an AD5X (one head, IFS)
the head's spool is the slot loaded now, so each filament change gets its
own value.

**FLSUN T1 and other Klipper printers** (one head, nothing that measures
pressure advance): the head's spool is Moonraker's active spool (read every
5 seconds, so a spool picked in Mainsail, Fluidd or HelixScreen counts too),
or with AFC the loaded lane's spool. Values come from Spoolman only: print a
pressure advance test, enter the result in the filament preset and push it
with LaneTag OrcaSync, or type it into the field in Spoolman. On the T1 the
field is `pa_t1_<nozzle>` (`pa_t1_04`) and the settings go in a
`[lanetag_klipper]` section in `lanetag_klipper_user.cfg`:

```ini
[lanetag_klipper]
pa_override: True
```

**Filament swaps.** A head whose spool changes while the print is paused (a
swap to print more filaments than the printer has slots) gets the new
spool's value straight away, before the print resumes. The new spool has to
be known: scan its tag (or assign it in Spoolman / the AFC panel) during
the pause. A spool swapped in without that keeps the old spool's value, and
the console line shows which spool it used.

Values are read from Spoolman in the background, when a head's spool
changes and when a print starts; a value not read yet leaves the slicer's.

#### Measure only what's missing: `pa_auto_calibrate` (Snapmaker U1, Creator 5)

```ini
[lanetag_klipper]
pa_record: True
pa_override: True
pa_auto_calibrate: missing
```

When a print starts, flow calibration measures only the heads whose spool's
filament has no value for that head's nozzle yet (or whose spool isn't
known); the others print
with their stored value. `always` measures every used head, `off` (default)
leaves it to the printer. The console says what each head gets:

```
PA T0: no auto PA, spool 29 SUNLU White has pa_u1_04 = 0.03
PA T2: auto PA runs (spool 91 Snapmaker SnapSpeed PLA Cocoa Brown has no pa_u1_04)
```

A print the U1's app or screen starts passes the filament use per tool, and
the U1 marks the heads the print uses. A print started with plain
`SDCARD_PRINT_FILE` (OrcaSlicer, Fluidd, Mainsail) doesn't, so the U1
marks none and its start steps (heating, feeding, flow calibration) skip
every head. With `pa_auto_calibrate` on, LaneTag for Klipper reads the
file's `; filament used [g]` line first and marks the used heads, through
the U1's tool map. Leave `FLOW_CALIBRATE` out of the printer preset's start
G-code: this setting turns it on or off per print.

On the Creator 5, Zmod's own Auto PA does the measuring when it is on
(`print_autopa`, the Auto PA choice in Zmod's color window or OrcaSlicer's
Flashforge send dialog). With `missing`, a head whose spool already has a
value gets that value instead of the test, and Zmod skips it.

`NFC_STATUS` shows the field and the last result.

#### Print options in the file (Snapmaker U1, Creator 5, AD5X with Zmod)

[LaneTag OrcaSync](https://github.com/DIEHARDave/lanetag-orcasync)'s export
window writes the tool map and print options it asked for near the top of
the G-code:

```
; lanetag_map = 0:2,1:0
; lanetag_bed_level = 1
; lanetag_timelapse = 0
; lanetag_auto_pa = missing
```

When `SDCARD_PRINT_FILE` starts that file and the printer is idle, LaneTag
for Klipper applies them in this order: the tool map (`lanetag_map`, slicer
tool `:` toolhead, both from 0) with `SET_PRINT_EXTRUDER_MAP`, then bed
leveling and timelapse with `SET_PRINT_PREFERENCES`, then marks the used
heads through the new map. `lanetag_auto_pa` (`missing`, `always` or `off`)
replaces `pa_auto_calibrate` for that print. A file without these lines
starts as before. This needs no setting; `printer.lanetag_klipper.pressure_advance.print_setup`
is `true` when the printer applies them.

On Zmod (Creator 5, AD5X) every print start reaches Klipper as
`_ZSDCARD_PRINT_FILE`: from Moonraker (OrcaSlicer's Moonraker host type,
Fluidd, Mainsail) and from Zmod's `orca_ff` service (OrcaSlicer's Flashforge
host type). LaneTag for Klipper reads the options there, also from a `.3mf`
("Use 3MF instead of G-code": the plate's G-code inside it):

- `lanetag_map`: the print starts with those slots (`T<tool>=<lane + 1>`),
  without Zmod's color window. A lane is a head on the Creator 5 and an IFS
  slot on the AD5X.
- `lanetag_bed_level`: Zmod's `print_leveling`.
- `lanetag_auto_pa` (Creator 5): `off` turns Zmod's `print_autopa` off;
  `missing` and `always` turn it on, and `missing` skips heads with a stored
  value (see `pa_auto_calibrate`).
- `lanetag_timelapse`: the timelapse plugin's setting in Moonraker, when the
  plugin is installed.

Zmod keeps `print_leveling`, `print_autopa` and the timelapse setting until
something changes them again, as its own color window does.

A sender that passes its own slots (`T<n>=`, as OrcaSlicer's Flashforge send
dialog does through `orca_ff`, also with "Use 3MF instead of G-code") made
its choices in its own window: its slots, bed leveling and Auto PA on/off
stand, and the file only adds timelapse and Auto PA `missing`.

#### Measuring between prints: `NFC_PA_CALIBRATE` (Snapmaker U1, Creator 5)

Measures the loaded spools now, without a print, and saves each value in
Spoolman like a print's Auto PA does:

```
NFC_PA_CALIBRATE HEAD=ALL MISSING=1
```

- `HEAD=ALL` (default), one head (`HEAD=2`) or a list (`HEAD=0,2`), counted from 0.
- `MISSING=1` (default) skips spools that already have a value for the head's
  nozzle; `MISSING=0` measures them again.
- A head without a Spoolman spool is skipped.
- `BACKGROUND=1` returns at once and runs the measurement next, for screens:
  `printer.lanetag_klipper.pressure_advance.calibration` gives `running` and the last
  console line (`message`), and `calibrate` is `true` where the command exists.

The printer's own test does the measuring, at the purge position, with
nothing on the bed. On the U1 that is `T<n>` and Snapmaker's
`FLOW_CALIBRATE`; on the Creator 5 it is Zmod's `_T_TEST_PA` (the test a
print's Auto PA runs), and the head goes back to its dock at the end. The
printer homes first when it needs to. Each head's heater is turned off after
its test. Only between prints, and only with one of the `pa_` options set.
The macro `PA_CALIBRATE` (same `HEAD` and `MISSING`) shows it as a button in
Fluidd and Mainsail; on the U1 it comes from `lanetag_macros.cfg`, which
`install.sh` links into `extended/klipper/`.

### Tag reader status for UIs (`lane_tags lanetag_klipper`)

LaneTag for Klipper publishes the Klipper object `lane_tags lanetag_klipper`, the tag reader part
of the [lane-status-spec](https://github.com/prestonbrown/lane-status-spec)
(section 2.4) for a reader that isn't the lane module itself. A UI can show
whether the reader answers and offer the lanes for a scanned tag:

```json
{"spec_version": "0.1", "version": "0.5.0",
 "tags": {"readers": {"lanetag_klipper": {"type": "pn532", "alive": true, "lanes": [],
                                 "port": "/dev/ttyUSB0"}},
          "lanes": {},
          "pending": {"uid": "04A1B2C3D4E5F6",
                      "spool": {"tracker": "spoolman", "id": "12"}}},
 "assign": "NFC_ASSIGN", "cancel": "NFC_CANCEL"}
```

* `type` is the reader chip: `pn532`, `rc522`, `pn5180`, or `ccid` for a
  PC/SC reader such as the ACR122U; `null` until a reader was found.
* LaneTag for Klipper's reader is one shared reader that tags are held up to, so it
  serves no lane and `tags.lanes` stays empty.
* `pending` is the scan waiting for a lane: its tag UID (`null` for a QR
  label) and Spoolman spool (`null` without one), or `null`.
* `assign` with `LANE=` settles it, `cancel` dismisses it.

## Network readers

[LaneTag Station Wi-Fi](https://github.com/DIEHARDave/LaneTag) is an ESP32
with a PN532 (I2C or HSU), an RC522 or a PN5180 (both SPI) that reads tags
over Wi-Fi, so one reader can serve several
printers and does not need a USB port on the printer. It sends the **whole
tag read** (UID, memory dump, which MIFARE keys opened which sector) to
LaneTag for Klipper, which treats it exactly like a tag on a USB reader: every format
is decoded here, the spool is looked up in Spoolman, the slot prompt appears
on the printer's screen, inserting filament picks the slot, and lane data is
filled in. The ESP32's web page can also pick the slot, or a reader can be
fixed to one slot (one reader per slot or toolhead): its scans then go
straight into that slot, without the prompt.

Readers talk to LaneTag for Klipper **through Moonraker** (port 7125): LaneTag for Klipper
registers Klipper endpoints (`lanetag_klipper/scan`, ...) that Moonraker publishes
on its HTTP API. There is no extra port or server on the printer, and
Moonraker's authorization applies (a reader outside `trusted_clients` needs
an API key). The protocol is in [docs/remote-api.md](docs/remote-api.md).

<a id="usb-bridge-for-pn532-rc522-and-pn5180"></a>

## LaneTag Bridge for PN532, RC522 and PN5180

LaneTag Bridge ([lanetag-usb-bridge](https://github.com/DIEHARDave/lanetag-bridge))
is an RFID/NFC to USB bridge: firmware for an ESP32 or Seeed XIAO (SAMD21,
RP2350) board that puts a PN532, an RC522 or a PN5180 on the printer's
USB port. The printer sees **a PN532 on a USB serial port** whichever chip is
fitted, so LaneTag for Klipper uses its PN532 driver for all three. There is nothing to
configure here: `reader: auto` (the default) finds the bridge, as does
`reader: pn532`.

- **PN532**: the bridge passes commands through to the chip.
- **RC522 / PN5180**: the bridge emulates a PN532 for ISO 14443A tags: NTAG,
  MIFARE Classic (so Bambu, Creality, Snapmaker and Qidi tags read as usual)
  and Type 4.
- **Boards**: ESP32-C3, S2, S3 and C6 show up as a USB CDC-ACM port
  (`/dev/ttyACM0`; on kernels without the driver, over usbfs). Classic ESP32
  boards use their CP210x or CH340 chip. The bridge also runs on the Seeed
  XIAO SAMD21 and XIAO RP2350; LaneTag for Klipper does not probe Seeed's USB vendor ID,
  so name the port for those (`device: /dev/ttyACM0`).

The bridge also reads ISO 15693 tags (OpenPrintTag) on a PN5180 through
commands of its own, but LaneTag for Klipper does not use them yet. Wiring, pins and
flashing are in the bridge's README.

**Status:** a PN532 on I2C through an ESP32-C3 bridge was found and read on
an AD5X with Zmod, and on a PC this driver decoded an OpenSpool NTAG216
through it. The RC522 and PN5180 through the bridge have not been run on
hardware yet.

(The thin SPI bridge protocol in [docs/pn5180-bridge.md](docs/pn5180-bridge.md),
where LaneTag for Klipper's own PN5180 and RC522 drivers do the chip work, has no
firmware. LaneTag Bridge covers the same chips.)

## Spoolman QR labels

[Spoolman](https://github.com/Donkie/Spoolman) prints a QR code label for
each spool. LaneTag for Klipper reads those labels with the printer's camera, so a
spool with a Spoolman label can be loaded without an NFC reader or tag.

### Printing labels

Print the labels from Spoolman's web UI: select spools and choose to print
QR code labels. Either QR content works:

| Spoolman QR content | Example | |
|---------------------|---------|--|
| Compact code (the default) | `WEB+SPOOLMAN:S-15` | Smallest code, easiest to read at a distance. |
| HTTP link | `http://spoolman.local:7912/spool/show/15` | Also opens the spool in a phone's browser. Makes a denser code. |

These are **spool** labels. Spoolman can also print **filament** labels
(`WEB+SPOOLMAN:F-<id>`, `.../filament/show/<id>`); those name a filament, not
a spool, so LaneTag for Klipper does not use them to set a slot.

Print the code large enough for the camera. Each of its small squares needs
about 2 to 3 camera pixels, so a bigger code reads from further away, and
the compact code beats the link at the same size.

### Scanning a label

1. Run `NFC_QR_SCAN`, or tap the **SCAN_QR_LABEL** macro in Mainsail, Fluidd
   or HelixScreen.
2. A prompt asks you to hold the label up to the camera. Hold it still,
   facing the camera and well lit, until the slot prompt appears. Laying it
   flat on the bed also works, but a label seen at a steep angle needs to be
   larger.
3. The slot prompt shows the Spoolman spool. Pick a slot or toolhead, or
   insert the filament into an empty one, exactly as with an NFC tag.

The scan keeps looking for up to 20 seconds (`qr_scan_time`, or
`NFC_QR_SCAN TIME=<s>`). If it finds nothing, the prompt says so and offers
**Try again**. `NFC_QR_CANCEL` stops it.

| Printer | Camera | Time per frame |
|---------|--------|----------------|
| AD5X, Zmod | 2048x1536, **3rd-party camera**, above and in front of the bed | about 2 s |
| Creator 5, Zmod | 1280x720, low, looking across the bed | about 2.3 s |
| AD5X, Kiln OS | 1280x720, decoded at half size | about 1 s |

In testing on Zmod, a printed Spoolman label was read within about 5
seconds on both printers, then assigned through zmod_afclite. Reports from
other setups and camera models are welcome.

A label points at a spool, but unlike an NFC tag it has no UID of its own, so
`bind_card_uid` does not apply to it. The spool must exist in Spoolman; a
label for a spool that has since been deleted gets "not in Spoolman".

### Other QR codes

The camera also reads QR codes made with any QR generator, using the same
formats as NFC tags: [OpenSpool](https://openspool.io) JSON
(`{"protocol":"openspool","type":"PLA","color_hex":"FF0000",...}`) and the
plain-text forms (`PLA:FF0000`, `PETG #00FF00`, `PLA Silk;123456;Brand`).
These work without Spoolman. Codes up to version 10 (271 bytes) are read.

### Settings

| Option | Default | |
|--------|---------|--|
| `qr_scan_time` | `20` | Seconds to keep looking. |
| `qr_snapshot_url` | Zmod: `http://127.0.0.1:8080/?action=snapshot`, Kiln OS: `http://127.0.0.1:8090/?action=snapshot` | Camera snapshot URL. The defaults are each firmware's first camera. |
| `qr_width` | Zmod: `1024`, Kiln OS: `640` | Large frames are scaled down towards this width; small codes are read again from a full-resolution crop. |
| `qr_decoder` | `auto` | JPEG decoder: `turbojpeg` (libturbojpeg in Zmod's chroot), `pillow` (Kiln OS ships it), `ffmpeg`, or `auto` (the first of these that is available). |
| `qr_chroot` | `/usr/data/.mod/.zmod` | Zmod: the chroot holding python3 and libturbojpeg. |
| `qr_ffmpeg` | | Path to ffmpeg; empty finds one on PATH or under `/usr/prog`. |

### If a label is not read

* Each scan keeps its camera frames in `/tmp/lanetag_klipper_qr/` on the printer.
  Look at them to see what the camera saw: often the label is too small, out
  of the picture, blurred by movement, or washed out by glare.
* The Klipper log has the time each frame took (`lanetag_klipper: camera frame ...`).
* After a scan, `NFC_DUMP` shows the QR code's text.
* A saved frame can be tried again by hand, over SSH. On Zmod (AD5X and
  Creator 5):

  ```sh
  cd /opt/config/mod_data/plugins/lanetag_klipper/python
  LD_LIBRARY_PATH=/usr/prog/Python-3.8.2/lib:/usr/prog/openssl-1.0.2d/lib \
    /usr/prog/Python-3.8.2/bin/python3 -m lanetag.camera \
    --image /tmp/lanetag_klipper_qr/frame01.jpg --verbose
  ```

  On Kiln OS:

  ```sh
  cd /data/ad5x/plugins/lanetag_klipper/python
  python3 -m lanetag.camera --image /tmp/lanetag_klipper_qr/frame01.jpg --verbose
  ```

  It prints the code's text, e.g. `{"frames": 1, "text": "WEB+SPOOLMAN:S-5"}`,
  or `"no QR code found"`.

### How it works

`NFC_QR_SCAN` starts a low-priority child process (`python/lanetag/camera.py`),
so Klipper itself does none of the image work. It fetches snapshots from the
camera streamer and turns each into a grayscale frame: with Pillow on Kiln
OS, with libturbojpeg in Zmod's chroot on Zmod (or with the firmware's
ffmpeg where its build can; the Creator 5's cannot). A QR reader written in
pure Python (`python/lanetag/qr.py`) then decodes it. The reader copes with
labels that are turned, tilted, or foreshortened to a third of their
height, as a label lying on the bed looks to the Creator 5's low camera.
The text it finds then takes the same path as an NFC tag's: the decoders,
the Spoolman lookup and the slot prompt.

## Commands

| Command | |
|---------|--|
| `NFC_STATUS` | Reader state, the last tag, enabled formats and keys. |
| `NFC_ASSIGN SLOT=<n>` or `LANE=<lane>` | Assign the scanned spool to a slot (the prompt's buttons run this). `LANE=` takes the lane name the printer's lane module uses (`lane2`, `T1`, an AFC lane), as `lane_tags lanetag_klipper` asks. |
| `NFC_CANCEL` | Close the prompt. |
| `NFC_PROMPT` | Show the prompt for the last tag again. |
| `NFC_CREATE_SPOOL` | Add the scanned filament to Spoolman. |
| `NFC_DUMP [RAW=1]` | Everything read from the last tag; `RAW=1` adds a memory dump. |
| `NFC_RESCAN` | Read the tag on the reader again. |
| `NFC_TEST_SCAN TEXT=PLA:FF0000` / `SPOOL=<id>` / `UID=<hex>` | Simulate a scan, to try the prompt and Spoolman flow without a reader. |
| `NFC_QR_SCAN [TIME=<s>]` | Read a Spoolman QR label with the printer camera (the `SCAN_QR_LABEL` macro runs this). |
| `NFC_QR_CANCEL` | Stop looking for a QR label. |
| `NFC_ENABLE` / `NFC_DISABLE` | Resume or ignore scans. |
| `NFC_SCREEN CLIENT=<name> LEASE=<s>` | For a printer screen that draws its own slot picker, such as [LaneTag for HelixScreen](https://github.com/DIEHARDave/lanetag-helixscreen). While the lease lasts, no slot prompt goes to Mainsail or Fluidd. The screen renews it; when it runs out, the prompt goes to the web UI again, also for a tag already waiting. `LEASE=0` ends it. Screens renew through the `lanetag_klipper/screen` endpoint instead ([docs/remote-api.md](docs/remote-api.md)), so the renewals stay out of the console. |
| `NFC_WRITE SPOOL=<id>` / `MATERIAL= COLOR= BRAND= NAME= [NOZZLE_TEMP= BED_TEMP= WEIGHT=]` `[FORMAT=auto\|openspool\|openprinttag] [TIMEOUT=60]` | Write a Spoolman spool, or the given filament, to the next tag on the reader. NTAG gets OpenSpool; an ISO 15693 tag (ICODE SLIX2) gets OpenPrintTag unless `FORMAT=openspool`. The same images LaneTag Station Wi-Fi writes. Only blank, OpenSpool, OpenPrintTag and Spoolman tags are overwritten; vendor (Bambu, Creality, ...), locked and unformatted tags are refused, and the write waits for another tag. Not on the Snapmaker U1's slot readers. |
| `NFC_WRITE_CANCEL` | Stop waiting for a tag to write. |
| `NFC_PA_SETUP [OVERRIDE=0\|1] [RECORD=0\|1] [AUTO=off\|missing\|always] [FIELDS=1\|0] [RESET=1]` | Pressure advance per spool, without editing the config: turns `pa_override`, `pa_record` and `pa_auto_calibrate` on or off at once, keeps the choice in `lanetag_pa_settings.json` next to `printer.cfg` (it wins over the config file; `RESET=1` deletes it) and creates the printer's Spoolman fields. `RECORD` and `AUTO` only on printers that measure (Creator 5, U1). No options: shows the current state. LaneTag OrcaSync's **Set up this printer** sends it. See [docs/pressure-advance.md](docs/pressure-advance.md). |
| `NFC_PA_CALIBRATE [HEAD=ALL\|<n>[,<n>]] [MISSING=1\|0]` | Snapmaker U1 and Creator 5, between prints: measure pressure advance for the loaded spools and save it in Spoolman (the `PA_CALIBRATE` macro runs this). See [Measuring between prints](#measuring-between-prints-nfc_pa_calibrate-snapmaker-u1-creator-5). |

`printer.lanetag_klipper` reports `state`, `reader`, `error`, `pending`,
`qr_scanning`, `remote` (the outcome of the last network reader scan) and
the `last` scan (UID, format, material, color, spool ID) for macros and
other clients. A QR scan has an empty UID. `screen` names the screen holding
the slot prompt (empty when none does), and while a tag waits, `choices`
holds what the prompt offers: `hint`, `create_spool`, and `slots` (each with
`slot`, `label`, `material`, `color`, `loaded`).
`write` follows the last `NFC_WRITE`: `state` (`waiting`, `done`,
`failed`), `title`, `format`, `spool`, `timeout`, `message`, and once done,
`written` (`OpenSpool` or `OpenPrintTag`).
`slot_reader` is true on a printer with a reader in each slot (Snapmaker
U1): it reads a spool as it loads, and `NFC_WRITE` is refused there.

OpenPrintTag needs an ISO 15693 reader (PN5180, ACR1552U). The PN532 and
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

## Reporting a tag

If a tag isn't recognized, scan it and run `NFC_DUMP RAW=1` (or
`tools/nfc_scan.py --raw --json`). Then open an issue with the output and
what the spool is. Remove anything private first.

## Development

```sh
uv sync
make check
```

The gate runs ruff format and lint over the non-exempt files, basedpyright,
and pytest. The reader tests need a POSIX system (`fcntl`,
`termios`): Linux or macOS, or WSL on Windows. Keep the code compatible
with Python 3.8, the oldest interpreter the tree documents. The Pillow
camera tests run when Pillow is installed.

Firmware specifics live in `python/lanetag/platforms/`: `klipper.py` (the
generic base) and `qidi.py` (the Valve Oil external spool) read and set the
slots, pick the lane_data writer and the camera defaults. Everything else
is shared. `qidi/lanetag_klipper.py` is the qidi entry point (linked into
the running Klipper's extras by `qidi/reconcile.sh`), `klipper/` holds the
generic installer's files, and `klipper/ff_nfc.py` loads installs from
before v0.12 under the old name, so they can move to the new one
([Renamed to lanetag_klipper](#renamed-to-lanetag_klipper-v0120)).
`python/lanetag/names.py` has the names, and `UPSTREAM.md` documents which
files stay byte-identical to upstream for cherry-picks.

The QR tests decode reference codes in `tests/vectors/qr/codes.json`. To
regenerate them, run `tests/vectors/qr/make_codes.py`, which needs
[segno](https://github.com/heuer/segno) (`pip install segno`); the plugin and
the tests themselves do not.

## Credits

* [OpenRFID](https://github.com/suchmememanyskill/OpenRFID) (GPL-3.0). The
  Bambu, Creality, Snapmaker, Qidi, Anycubic, Elegoo, TigerTag, OpenSpool,
  OpenTag3D and SpoolEase decoders are adapted from it, as is the bundled
  TigerTag ID database. OpenRFID builds on the
  [Bambu Research Group RFID guide](https://github.com/Bambu-Research-Group/RFID-Tag-Guide)
  and [DnG-Crafts ACE-RFID](https://github.com/DnG-Crafts/ACE-RFID).
* Snapmaker U1 tag research by
  [DnG-Crafts](https://github.com/DnG-Crafts/U1-RFID),
  [SnapmakerResearchGroup](https://github.com/SnapmakerResearchGroup/RFID) and the
  [Proxmark3](https://github.com/RfidResearchGroup/proxmark3) key generator.
* [OpenPrintTag](https://github.com/prusa3d/OpenPrintTag) by Prusa Research.
  The test vectors in `tests/vectors/openprinttag` are MIT licensed; see the
  LICENSE file there.
* [Spoolman](https://github.com/Donkie/Spoolman) by Donkie, whose QR labels
  LaneTag for Klipper reads. The QR reader in `python/lanetag/qr.py` is written from the QR
  code standard (ISO/IEC 18004) and follows the detector design ZXing made
  common. Its reference codes were made with [segno](https://github.com/heuer/segno).
* [nfc2klipper](https://github.com/bofh69/nfc2klipper) and
  [klipper-nfc-daemon](https://github.com/DIEHARDave/klipper-nfc-daemon) for
  the Spoolman conventions and the scan-then-pick-a-slot flow.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
