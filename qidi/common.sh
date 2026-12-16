# Shared plumbing for the qidi install scripts: environment defaults,
# messaging, root actions and the printer.cfg includes. Root actions run
# through sudo as the Klipper user, directly as root (the reconcile unit),
# or land in $VALVETAG_ACTION_LOG when VALVETAG_SANDBOX is set, which is how
# tests/test_qidi_install.py exercises these scripts.

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
PRINTER_DATA="${PRINTER_DATA:-${HOME}/printer_data}"
CONFIG_DIR="${PRINTER_DATA}/config"
PRINTER_CFG="${CONFIG_DIR}/printer.cfg"
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
UNIT="valvetag-qidi-reconcile.service"
WATCH_PATH="valvetag-vo-update-watch.path"
WATCH_SERVICE="valvetag-vo-update-watch.service"
UPDATE_CONF_NAME="valvetag.conf"
LAUNCHER="${VO_LAUNCHER:-/usr/local/lib/vo_klipper_launch.py}"
SAVE_MARK="#*# <---------------------- SAVE_CONFIG ---------------------->"

msg() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mNOTE:\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

run_root() {
    if [ -n "${VALVETAG_SANDBOX:-}" ]; then
        printf '%s\n' "$*" >> "${VALVETAG_ACTION_LOG:?set VALVETAG_ACTION_LOG with VALVETAG_SANDBOX}"
    elif [ "$(id -u)" -eq 0 ]; then
        "$@"
    else
        sudo "$@"
    fi
}

klipper_tree() {
    # The tree the scripts touch: KLIPPER_DIR wins; else what Valve Oil's
    # launcher says will run at the next start; else QIDI's stock tree.
    if [ -n "${KLIPPER_DIR:-}" ]; then
        printf '%s\n' "$KLIPPER_DIR"
        return
    fi
    if [ -f "$LAUNCHER" ]; then
        choice=$(python3 "$LAUNCHER" --check 2> /dev/null |
                 python3 -c 'import json, sys
print(json.load(sys.stdin).get("would_run", ""))' 2> /dev/null) || choice=""
        if [ "$choice" = "valve_oil" ]; then
            printf '%s\n' "${VO_KLIPPER_DIR:-${HOME}/vo-klipper}"
            return
        fi
    fi
    printf '%s\n' "${HOME}/klipper"
}

print_state() {
    # Moonraker's print_stats state, or "" when Moonraker cannot answer.
    # The sandbox never leaves the machine: tests seed the answer with
    # VALVETAG_FAKE_PRINT_STATE.
    if [ -n "${VALVETAG_SANDBOX:-}" ]; then
        printf '%s\n' "${VALVETAG_FAKE_PRINT_STATE:-}"
        return
    fi
    curl -s -m 5 "http://127.0.0.1:7125/printer/objects/query?print_stats=state" 2> /dev/null |
        sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p'
}

klippy_halted() {
    # True when klippy is down in a way a restart fixes: the unit exited
    # over the missing section (systemd failed), or klippy is held in its
    # own error/shutdown state (Moonraker reports it, unit still active).
    # The sandbox never queries the host's systemd; tests seed the verdict
    # with VALVETAG_FAKE_KLIPPY_HALTED.
    if [ -n "${VALVETAG_SANDBOX:-}" ]; then
        [ -n "${VALVETAG_FAKE_KLIPPY_HALTED:-}" ]
        return
    fi
    if systemctl is-failed --quiet klipper.service; then
        return 0
    fi
    state=$(curl -s -m 5 "http://127.0.0.1:7125/printer/info" 2> /dev/null |
        sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p')
    [ "$state" = "shutdown" ] || [ "$state" = "error" ]
}

add_includes() {
    # An older install's [include ff_nfc.cfg] or [include
    # lanetag_klipper.cfg] line becomes [include valvetag.cfg]; missing
    # [include] lines are appended above SAVE_CONFIG's block, which must
    # stay last.
    local old_include
    for old_include in "ff_nfc.cfg" "lanetag_klipper.cfg"; do
        if grep -qxF "[include $old_include]" "$PRINTER_CFG"; then
            cp "$PRINTER_CFG" "${PRINTER_CFG}.valvetag.bak"
            sed "s#^\[include ${old_include//./\\.}\]#[include valvetag.cfg]#" \
                "${PRINTER_CFG}.valvetag.bak" > "${PRINTER_CFG}.valvetag.new"
            mv "${PRINTER_CFG}.valvetag.new" "$PRINTER_CFG"
        fi
    done
    local include
    for include in "[include valvetag.cfg]" "[include qidi_user.cfg]"; do
        grep -qxF "$include" "$PRINTER_CFG" && continue
        cp "$PRINTER_CFG" "${PRINTER_CFG}.valvetag.bak"
        awk -v inc="$include" -v mark="$SAVE_MARK" '
            !done && index($0, mark) == 1 { print inc; print ""; done = 1 }
            { print }
            END { if (!done) { print ""; print inc } }' "${PRINTER_CFG}.valvetag.bak" \
            > "${PRINTER_CFG}.valvetag.new"
        # Same-filesystem rename: a killed run cannot leave printer.cfg
        # truncated.
        mv "${PRINTER_CFG}.valvetag.new" "$PRINTER_CFG"
    done
}

render_update_conf() {
    # The Moonraker update-manager entry, rendered once with the clone's
    # path and origin baked in and never overwritten afterwards (an
    # owner-enabled entry survives updates). is_enabled stays false: the
    # QIDI Moonraker build ships the update_manager component unloaded,
    # and qidi/update.sh is the operative update path.
    local target="${CONFIG_DIR}/${UPDATE_CONF_NAME}"
    [ -f "$target" ] && return
    local origin
    origin="$(git -C "$REPO_DIR" remote get-url origin 2> /dev/null)" || origin="file://${REPO_DIR}"
    { sed -e "s#@REPO_DIR@#${REPO_DIR}#g" -e "s#@ORIGIN_URL@#${origin}#g" \
        "${REPO_DIR}/qidi/${UPDATE_CONF_NAME}"
      printf "is_enabled: false\n"; } > "$target"
}

add_moonraker_include() {
    local include="[include valvetag.conf]"
    [ -f "$MOONRAKER_CONF" ] || return
    grep -qxF "$include" "$MOONRAKER_CONF" && return
    cp "$MOONRAKER_CONF" "${MOONRAKER_CONF}.valvetag.bak"
    printf '\n%s\n' "$include" >> "$MOONRAKER_CONF"
}

strip_old_moonraker_include() {
    # The lanetag era's include line goes once the valvetag entry is in.
    [ -f "$MOONRAKER_CONF" ] || return 0
    grep -qxF "[include lanetag-klipper.conf]" "$MOONRAKER_CONF" || return 0
    cp "$MOONRAKER_CONF" "${MOONRAKER_CONF}.valvetag.bak"
    grep -vxF "[include lanetag-klipper.conf]" "${MOONRAKER_CONF}.valvetag.bak" > "$MOONRAKER_CONF"
}

remove_moonraker_include() {
    [ -f "$MOONRAKER_CONF" ] || return 0
    grep -q -e '\[include valvetag\.conf\]' -e '\[include lanetag-klipper\.conf\]' \
        "$MOONRAKER_CONF" || return 0
    cp "$MOONRAKER_CONF" "${MOONRAKER_CONF}.valvetag-uninstall.bak"
    grep -v -e '\[include valvetag\.conf\]' -e '\[include lanetag-klipper\.conf\]' \
        "${MOONRAKER_CONF}.valvetag-uninstall.bak" > "$MOONRAKER_CONF"
}

render_unit() {
    # Render one unit (its name as $1) with the paths baked in. UNIT_DIR is
    # root-owned on the printer: render beside the clone (writable), then
    # mv into place over sudo. The sandbox's UNIT_DIR is qidi-owned, so
    # the mv is plain there.
    local unit="$1"
    local tmp="${REPO_DIR}/qidi/.${unit}.new"
    sed -e "s#@REPO_DIR@#${REPO_DIR}#g" -e "s#@PRINTER_DATA@#${PRINTER_DATA}#g" \
        -e "s#@KLIPPER_DIR@#${KLIPPER_DIR:-}#g" \
        "${REPO_DIR}/qidi/${unit}" > "$tmp"
    if [ -n "${VALVETAG_SANDBOX:-}" ]; then
        mv "$tmp" "${UNIT_DIR}/${unit}"
    else
        run_root mv "$tmp" "${UNIT_DIR}/${unit}"
        run_root chown root:root "${UNIT_DIR}/${unit}"
        run_root chmod 644 "${UNIT_DIR}/${unit}"
    fi
}

restart_services() {
    msg "Restarting Moonraker and Klipper"
    if [ -n "${VALVETAG_SANDBOX:-}" ]; then
        printf '%s\n' "systemctl restart moonraker" "systemctl restart klipper" \
            >> "${VALVETAG_ACTION_LOG:?set VALVETAG_ACTION_LOG with VALVETAG_SANDBOX}"
        return
    fi
    sudo systemctl restart moonraker
    state=$(print_state)
    case "$state" in
        printing|paused) echo "A print is $state; valve-tag starts at Klipper's next restart." ;;
        *) sudo systemctl restart klipper ;;
    esac
}
