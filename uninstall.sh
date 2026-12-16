#!/bin/bash
# valve-tag uninstaller. Thin entry point: the real uninstaller is
# qidi/uninstall.sh (see it for what is removed; the clone with your
# qidi_user.cfg stays unless you delete it yourself).
#
#   cd valve-tag && ./uninstall.sh
set -e
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/qidi/uninstall.sh" "$@"
