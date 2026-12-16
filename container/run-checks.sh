#!/bin/bash
# Builds the container harness image and runs the end-to-end scenario
# inside it. This is the sanctioned way to execute install.sh,
# uninstall.sh and update-watch.sh end to end; never run those scripts
# against a host. See container/scenario.sh for what is exercised.
set -e
cd "$(dirname "${BASH_SOURCE[0]}")/.."

docker build -f container/Dockerfile -t valvetag-check .
exec docker run --rm -v "$(pwd)":/src:ro valvetag-check
