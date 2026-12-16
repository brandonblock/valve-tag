#!/bin/bash
# Fired by valvetag-vo-update-watch.path when the Valve Oil updater touches
# the klipper tree: re-runs the reconcile (the updater wipes the valvetag
# module link with the tree), then restarts klippy if the update halted it
# over the missing link. Idempotent and rate-limited by the unit; safe to
# fire repeatedly during an update.
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

# The rendered unit bakes KLIPPER_DIR; resolve it the same way install.sh
# does when triggered by hand.
KLIPPER_DIR="${KLIPPER_DIR:-$(klipper_tree)}"
[ -d "${KLIPPER_DIR}/klippy/extras" ] || die "no Klipper at ${KLIPPER_DIR} (set KLIPPER_DIR)"

msg "Checking the module link (${KLIPPER_DIR})"
link="${KLIPPER_DIR}/klippy/extras/valvetag.py"
if [ -e "$link" ] && [ "$(readlink -f "$link")" = "${REPO_DIR}/qidi/valvetag.py" ]; then
    msg "Module link intact; nothing wiped"
else
    msg "Module link missing or stale; re-running the reconcile"
    bash "${REPO_DIR}/qidi/reconcile.sh"
fi

# A klippy that exited over the missing section shows as a failed unit; one
# still held in klippy's own error state shows through Moonraker. Either
# gets a restart once the link is back - never while a print is live.
if klippy_halted; then
    state="$(print_state)"
    if [ "$state" = "printing" ] || [ "$state" = "paused" ]; then
        warn "Klipper is halted but a print is live; it will start cleanly on the next restart"
    else
        msg "Klipper was halted by the update; restarting"
        run_root systemctl restart klipper.service
    fi
fi
