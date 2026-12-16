#!/bin/bash
# Removes what qidi/install.sh added: the module link, the config
# symlinks, the printer.cfg includes, the udev rule and the reconcile
# unit. The clone stays (your qidi_user.cfg with it); delete it afterwards
# if you like. Run as the user Klipper runs as.

set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

[ "$(id -u)" -ne 0 ] || die "run as the user Klipper runs as, not root"
KLIPPER_DIR="$(klipper_tree)"

msg "Disabling and removing the reconcile and update-watch units"
# A watch oneshot still running would re-create what this script removes.
run_root systemctl stop "${WATCH_SERVICE}" 2> /dev/null || true
run_root systemctl disable --now "${UNIT}" 2> /dev/null || true
run_root systemctl disable --now "${WATCH_PATH}" 2> /dev/null || true
# Older installs' units go too.
run_root systemctl disable --now lanetag-qidi-reconcile.service 2> /dev/null || true
if [ -n "${VALVETAG_SANDBOX:-}" ]; then
    rm -f "${UNIT_DIR}/${UNIT}" "${UNIT_DIR}/${WATCH_PATH}" "${UNIT_DIR}/${WATCH_SERVICE}" \
        "${UNIT_DIR}/lanetag-qidi-reconcile.service"
else
    run_root rm -f "${UNIT_DIR}/${UNIT}" "${UNIT_DIR}/${WATCH_PATH}" "${UNIT_DIR}/${WATCH_SERVICE}" \
        "${UNIT_DIR}/lanetag-qidi-reconcile.service"
fi
run_root systemctl daemon-reload

msg "Removing the module link and the config includes"
# Also anything an older install (ff_nfc, lanetag_klipper) left linked.
rm -f "${KLIPPER_DIR}/klippy/extras/valvetag.py" \
    "${KLIPPER_DIR}/klippy/extras/ff_nfc.py" \
    "${KLIPPER_DIR}/klippy/extras/lanetag_klipper.py"
# The git-exclude entry reconcile adds (keeps Moonraker from calling the
# checkout dirty) goes with the link.
exclude="${KLIPPER_DIR}/.git/info/exclude"
if [ -f "$exclude" ]; then
    sed -i '/klippy\/extras\/valvetag\.py/d' "$exclude" 2> /dev/null || true
fi
if [ -f "$PRINTER_CFG" ] && grep -q -e '\[include ff_nfc\.cfg\]' -e '\[include lanetag_klipper\.cfg\]' \
    -e '\[include valvetag\.cfg\]' -e '\[include qidi_user\.cfg\]' "$PRINTER_CFG"; then
    cp "$PRINTER_CFG" "${PRINTER_CFG}.valvetag-uninstall.bak"
    grep -vx -e '\[include ff_nfc\.cfg\]' -e '\[include lanetag_klipper\.cfg\]' \
        -e '\[include valvetag\.cfg\]' -e '\[include qidi_user\.cfg\]' \
        "${PRINTER_CFG}.valvetag-uninstall.bak" > "$PRINTER_CFG"
fi
# Symlinks into the clone; your own settings elsewhere stay.
rm -f "${CONFIG_DIR}/valvetag.cfg" "${CONFIG_DIR}/ff_nfc.cfg" "${CONFIG_DIR}/lanetag_klipper.cfg"
rm -f "${CONFIG_DIR}/qidi_user.cfg"

msg "Removing the Moonraker update manager entry"
remove_moonraker_include
rm -f "${CONFIG_DIR}/${UPDATE_CONF_NAME}" "${CONFIG_DIR}/lanetag-klipper.conf"

msg "Removing the udev rule"
run_root rm -f /etc/udev/rules.d/99-valvetag.rules /etc/udev/rules.d/99-lanetag-klipper.rules
run_root udevadm control --reload-rules

restart_services

msg "Done. valve-tag is off this printer."
