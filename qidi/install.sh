#!/bin/bash
# valve-tag (valve-tag) installer for Qidi printers on
# Valve Oil (Max 3, Max 4, Plus4, ...): the external spool (slot 16), via
# the "qidi" platform. This is the only installer in the
# tree; see README.md.
#
#   git clone <your valve-tag checkout>
#   <clone>/qidi/install.sh
#
# Run it as the user Klipper runs as (not root); sudo is used for the udev
# rule, the group and the services. Running it again is safe: every step is
# idempotent, and qidi/reconcile.sh (installed as a boot-time oneshot)
# re-applies symlinks, config includes, the unit and the udev rule after
# QIDI firmware updates wipe them. Your settings go in qidi/qidi_user.cfg
# (survives updates; linked into printer_data/config).
#
# Environment: PRINTER_DATA (default ~/printer_data), KLIPPER_DIR (default:
# what vo_klipper_launch.py --check says will run, else ~/klipper),
# REPO_DIR (default: the clone this script lives in), UNIT_DIR (default
# /etc/systemd/system).

set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

[ "$(id -u)" -ne 0 ] || die "run as the user Klipper runs as, not root (sudo is used where needed)"
command -v python3 > /dev/null || die "python3 not found"
[ -f "$PRINTER_CFG" ] || die "$PRINTER_CFG not found (set PRINTER_DATA)"

msg "Finding the Klipper tree that runs"
KLIPPER_DIR="$(klipper_tree)"
[ -d "${KLIPPER_DIR}/klippy/extras" ] || die "no Klipper at ${KLIPPER_DIR} (set KLIPPER_DIR)"
msg "Using ${KLIPPER_DIR}"

msg "Applying the module link, config includes, unit and udev rule"
bash "${REPO_DIR}/qidi/reconcile.sh"

if [ -z "${VALVETAG_SANDBOX:-}" ] &&
    systemctl is-active --quiet pcscd.socket pcscd.service 2> /dev/null; then
    warn "pcscd is running and claims PC/SC readers (ACR122U, ACR1552U) before valve-tag can."
    warn "If you use one of those, stop it: sudo systemctl disable --now pcscd.socket pcscd.service"
fi

# The shipped qidi_user.cfg aims filament_db at VO's filament library;
# on older firmware it is not there and catalog lookups quietly degrade
# to the qidi_filament_id extra alone.
db="$(sed -n 's/^filament_db:[[:space:]]*//p' "${CONFIG_DIR}/qidi_user.cfg" 2> /dev/null | head -1)"
if [ -n "$db" ] && [ ! -f "$db" ]; then
    warn "filament_db points at ${db}, which this firmware does not have;"
    warn "vendor and Generic catalog lookups stay off until it exists (VO 26.12.14.1+ ships it)"
fi

restart_services

msg "Done. Plug in the reader on the front USB port and run NFC_STATUS in the console."
echo "    A new group membership (plugdev) needs a reboot before Klipper has it."
echo "    Undo: bash ${REPO_DIR}/qidi/uninstall.sh"
