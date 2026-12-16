# valve-tag container harness: a stand-in printer (fake Valve Oil tree,
# fake systemd, fake Moonraker) where install.sh, update-watch.sh and
# uninstall.sh run their real sudo/root paths without touching a host.
# Run via `make container-check`; see container/scenario.sh for the steps.
FROM debian:bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends git python3 sudo ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# The scripts insist on a non-root caller and reach root through sudo; the
# fake binaries live in /usr/local/bin, which both the user PATH and sudo's
# secure_path search first. plugdev exists so usermod -aG succeeds.
RUN useradd -m -u 1000 printer \
 && groupadd -f plugdev \
 && mkdir -p /etc/systemd/system /etc/udev/rules.d \
 && echo "printer ALL=(ALL:ALL) NOPASSWD: ALL" > /etc/sudoers.d/printer \
 && chmod 0440 /etc/sudoers.d/printer

COPY container/fakes/systemctl container/fakes/udevadm container/fakes/curl /usr/local/bin/
COPY container/scenario.sh /opt/scenario.sh
RUN chmod 0755 /usr/local/bin/systemctl /usr/local/bin/udevadm /usr/local/bin/curl /opt/scenario.sh

USER printer
WORKDIR /home/printer
CMD ["/bin/bash", "/opt/scenario.sh"]
