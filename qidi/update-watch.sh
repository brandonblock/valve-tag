#!/bin/bash
# Fired by valvetag-vo-update-watch.path when the Valve Oil updater touches
# the klipper tree: re-runs the reconcile (the updater wipes the valvetag
# module link with the tree), then restarts klippy if the update halted it
# over the missing link. Idempotent; safe to fire repeatedly during an
# update - the unit's trigger limit drops excess fires and the paired
# service debounces them.
set -e
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"

# The rendered unit bakes KLIPPER_DIR; resolve it the same way install.sh
# does when triggered by hand.
KLIPPER_DIR="${KLIPPER_DIR:-$(klipper_tree)}"
if [ ! -d "${KLIPPER_DIR}/klippy/extras" ]; then
    # Mid-swap: the updater has the tree disassembled right now. Exit 0
    # and wait - the path unit re-fires when the tree reappears - instead
    # of fast-failing into the start rate limit.
    msg "No Klipper at ${KLIPPER_DIR} right now; waiting for the tree to reappear"
    exit 0
fi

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
# gets a restart once the link is back - but only on a state that is
# certainly not a live print. Moonraker unreachable (or slow past the 5s
# timeout) reports nothing: no restart, the guard fails closed, and the
# halted klippy heals at the next restart or boot.
if klippy_halted; then
    state="$(print_state)"
    case "$state" in
        idle|complete|standby|cancelled|error|shutdown)
            msg "Klipper was halted by the update; restarting"
            run_root systemctl restart klipper.service
            ;;
        printing|paused)
            warn "Klipper is halted but a print is live; it will start cleanly on the next restart"
            ;;
        *)
            warn "Klipper is halted but Moonraker reports no state; leaving it for the next restart"
            ;;
    esac
fi
