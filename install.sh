#!/bin/bash
# valve-tag installer. Thin entry point: the real installer is
# qidi/install.sh (see it for options and what it does).
#
#   git clone <repository URL> valve-tag
#   cd valve-tag && ./install.sh
#
# Uninstall: ./uninstall.sh
set -e
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/qidi/install.sh" "$@"
