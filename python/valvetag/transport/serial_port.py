"""Raw serial port over termios, standing in for pyserial (which a
printer's Python does not always ship). With kernel drivers, USB-serial
bridges (CH340, CP210x, PL2303, FTDI) and CDC-ACM devices appear as
/dev/ttyUSB* and /dev/ttyACM*; without them usb_serial.py drives the
common ones."""

# The fd is None before open() and after close(); every use below runs on
# an open port, so the termios/select/os call sites skip the Optional check.
# pyright: reportArgumentType=false

from __future__ import annotations

import contextlib
import errno
import fcntl
import glob
import os
import select
import struct
import termios
import time
from collections.abc import Callable


class SerialError(IOError):
    pass


def read_exact(read: Callable[[int, float], bytes], size: int, timeout: float) -> bytes:
    """Exactly size bytes through the bound read callable, or fewer on timeout."""
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while len(buf) < size:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        buf += read(size - len(buf), remaining)
    return bytes(buf)


class SerialPort:
    def __init__(self, path: str, baud: int = 115200) -> None:
        self.path = path
        self.baud = baud
        self.fd: int | None = None

    def open(self) -> None:
        speed = getattr(termios, f"B{int(self.baud)}", None)
        if speed is None:
            raise SerialError(f"unsupported baud rate {int(self.baud)}")
        try:
            fd = os.open(self.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as exc:
            raise SerialError(f"{self.path}: {exc.strerror}") from exc
        try:
            # Exclusive use, so a second plugin instance cannot interleave.
            fcntl.ioctl(fd, termios.TIOCEXCL)
            attrs = termios.tcgetattr(fd)
            cc = attrs[6]
            cc[termios.VMIN] = 0
            cc[termios.VTIME] = 0
            # Raw 8N1, no flow control, no modem-line hangup on close.
            termios.tcsetattr(
                fd,
                termios.TCSANOW,
                [
                    0,
                    0,
                    termios.CS8 | termios.CREAD | termios.CLOCAL,
                    0,
                    speed,
                    speed,
                    cc,
                ],
            )
            # Keep DTR/RTS low: some PN532 boards wire them to reset or
            # power, and toggling them disturbs the chip.
            lines = struct.pack("I", termios.TIOCM_DTR | termios.TIOCM_RTS)
            # CDC-ACM devices without modem lines reject the ioctl.
            with contextlib.suppress(OSError):
                fcntl.ioctl(fd, termios.TIOCMBIC, lines)
            termios.tcflush(fd, termios.TCIOFLUSH)
        except (OSError, termios.error) as exc:
            os.close(fd)
            raise SerialError(f"{self.path}: {exc}") from exc
        self.fd = fd

    def close(self) -> None:
        if self.fd is not None:
            with contextlib.suppress(OSError):
                os.close(self.fd)
            self.fd = None

    def write(self, data: bytes, timeout: float = 1.0) -> None:
        deadline = time.monotonic() + timeout
        view = memoryview(bytes(data))
        while view:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SerialError(f"{self.path}: write timed out")
            _, ready, _ = select.select([], [self.fd], [], remaining)
            if not ready:
                continue
            try:
                count = os.write(self.fd, view)
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EINTR):
                    continue
                raise SerialError(f"{self.path}: {exc.strerror}") from exc
            view = view[count:]

    def read(self, size: int, timeout: float) -> bytes:
        """Up to size bytes, waiting at most timeout for the first ones."""
        ready, _, _ = select.select([self.fd], [], [], max(0.0, timeout))
        if not ready:
            return b""
        try:
            data = os.read(self.fd, size)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EINTR):
                return b""
            raise SerialError(f"{self.path}: {exc.strerror}") from exc
        if not data:
            # select() said readable but there was nothing: device unplugged.
            raise SerialError(f"{self.path}: device disconnected")
        return data

    def read_exact(self, size: int, timeout: float) -> bytes:
        return read_exact(self.read, size, timeout)

    def flush_input(self) -> None:
        termios.tcflush(self.fd, termios.TCIFLUSH)


def usb_serial_ports() -> list[tuple[str, str, str, str]]:
    """[(path, vid, pid, product)] for USB serial ports, from sysfs."""
    ports = []
    for path in sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")):
        name = os.path.basename(path)
        vid = pid = product = ""
        device = os.path.realpath(f"/sys/class/tty/{name}/device")
        # Walk up from the interface to the USB device that has idVendor.
        for _ in range(4):
            if os.path.exists(os.path.join(device, "idVendor")):
                vid = _read_sysfs(device, "idVendor")
                pid = _read_sysfs(device, "idProduct")
                product = _read_sysfs(device, "product")
                break
            device = os.path.dirname(device)
        ports.append((path, vid.lower(), pid.lower(), product))
    return ports


def _read_sysfs(directory: str, name: str) -> str:
    try:
        with open(os.path.join(directory, name)) as handle:
            return handle.read().strip()
    except OSError:
        return ""
