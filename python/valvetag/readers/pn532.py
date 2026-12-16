"""NXP PN532 over HSU (UART), usually on a board with a USB-serial bridge
(CH340, CP2102, PL2303, FTDI) or wired to one. ISO 14443A only: NTAG /
Ultralight, MIFARE Classic and ISO-DEP (Type 4). The PN532 cannot read
ISO 15693 (OpenPrintTag) tags; use a PN5180 or an ACR1552U for those.

PN532 boards must be switched to HSU/UART mode (both DIP switches off on
the common red and blue boards)."""

from __future__ import annotations

# The port and the chip are None until open() succeeds and again after
# close(); every use below runs on an open reader, and poll() checks the
# chip before driving it.
# pyright: reportOptionalMemberAccess=false
import contextlib
import logging
import time
from collections.abc import Callable
from typing import Any, Literal

from ..names import LOGGER_NAME
from ..tag import TECH_ISO14443A, Tag
from ..transport.serial_port import SerialError, SerialPort
from ..transport.usb_serial import UsbSerialPort, make_port
from .base import CardSession, KeySet, Reader, ReaderError

LOGGER = logging.getLogger(LOGGER_NAME)

_PREAMBLE = b"\x00\x00\xff"
_ACK = b"\x00\x00\xff\x00\xff\x00"
# Long enough of a 0x55 run to wake a PN532 from power-down in HSU mode.
_WAKEUP = b"\x55\x55" + b"\x00" * 14

CMD_GET_FIRMWARE_VERSION = 0x02
CMD_SAM_CONFIGURATION = 0x14
CMD_RF_CONFIGURATION = 0x32
CMD_IN_DATA_EXCHANGE = 0x40
CMD_IN_COMMUNICATE_THRU = 0x42
CMD_IN_LIST_PASSIVE_TARGET = 0x4A
CMD_IN_RELEASE = 0x52

MIFARE_READ = 0x30
NTAG_WRITE = 0xA2
MIFARE_AUTH_A = 0x60
MIFARE_AUTH_B = 0x61

# Polls in a row that must miss a card before it counts as removed; one
# missed poll is often just the card at the edge of the field.
REMOVAL_MISSES = 2


class Pn532Error(IOError):
    """The PN532 answered wrongly or not at all (often: no card in range)."""


class Pn532LinkError(ReaderError):
    """The serial link failed (adapter unplugged); the reader is reopened."""


# Failed commands in a row after which the PN532 is reopened.
MAX_FAILURES = 5


class Pn532:
    """PN532 command layer on a serial port."""

    def __init__(self, port: SerialPort | UsbSerialPort) -> None:
        self.port = port
        # Bytes received but not consumed yet: the ACK and the response
        # often arrive in the same read.
        self._rx = bytearray()

    def wake(self) -> None:
        """Wake the PN532 into normal mode (no SAM). After power-up it is in
        LowVbat mode and accepts only SAMConfiguration, sent right behind
        the 0x55 wakeup run (as libnfc does); other commands go unanswered."""
        self.command(CMD_SAM_CONFIGURATION, b"\x01\x14\x01", timeout=0.5, wake=True)

    def command(
        self, cmd: int, params: bytes = b"", timeout: float = 1.0, wake: bool = False
    ) -> bytes:
        """Send a command and return the response data after the response
        code, or raise Pn532Error. wake sends the wakeup run in front."""
        body = bytes([0xD4, cmd]) + bytes(params)
        length = len(body)
        frame = (
            _PREAMBLE
            + bytes([length, (-length) & 0xFF])
            + body
            + bytes([(-sum(body)) & 0xFF, 0x00])
        )
        if wake:
            frame = _WAKEUP + frame
        self.port.flush_input()
        del self._rx[:]
        try:
            self.port.write(frame)
            ack = self._read_frame(min(timeout, 0.5))
            if ack != "ack":
                raise Pn532Error(f"PN532 did not acknowledge command 0x{cmd:02X}")
            response = self._read_frame(timeout)
        except SerialError as exc:
            raise Pn532LinkError(str(exc)) from exc
        if response in (None, "ack"):
            raise Pn532Error(f"PN532 did not answer command 0x{cmd:02X}")
        if len(response) < 2 or response[0] != 0xD5 or response[1] != cmd + 1:
            raise Pn532Error(f"PN532 sent an unexpected response to 0x{cmd:02X}")
        return response[2:]

    def _read_frame(self, timeout: float) -> Literal["ack"] | bytes | None:
        """'ack', the frame body (TFI onwards), or None on timeout."""
        deadline = time.monotonic() + timeout
        buf = self._rx
        while True:
            start = buf.find(_PREAMBLE)
            if start >= 0 and len(buf) >= start + 5:
                length, lcs = buf[start + 3], buf[start + 4]
                if length == 0 and lcs == 0xFF:
                    del buf[: start + 6]
                    return "ack"
                if (length + lcs) & 0xFF != 0:
                    del buf[: start + 1]  # not a frame start; resync
                    continue
                end = start + 5 + length + 2
                if len(buf) >= end:
                    body = bytes(buf[start + 5 : start + 5 + length])
                    checksum = buf[start + 5 + length]
                    del buf[:end]
                    if (sum(body) + checksum) & 0xFF != 0:
                        raise Pn532Error("PN532 frame checksum error")
                    if body == b"\x7f":
                        raise Pn532Error("PN532 reported a syntax error")
                    return body
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            buf += self.port.read(64, remaining)


class Pn532Session(CardSession):
    def __init__(self, reader: Pn532Reader, target: dict[str, Any]) -> None:
        self.reader = reader
        self.tech = TECH_ISO14443A
        self.uid = target["uid"]
        self.atqa = target["atqa"]
        self.sak = target["sak"]

    def _exchange(self, data: bytes, timeout: float = 1.0) -> bytes | None:
        try:
            resp = self.reader.chip.command(CMD_IN_DATA_EXCHANGE, b"\x01" + data, timeout)
        except Pn532Error:
            return None
        if not resp or resp[0] & 0x3F:
            return None
        return resp[1:]

    def type2_read(self, page: int) -> bytes | None:
        data = self._exchange(bytes([MIFARE_READ, page]))
        return data if data is not None and len(data) >= 16 else None

    def type2_write(self, page: int, data: bytes) -> bool:
        return self._exchange(bytes([NTAG_WRITE, page]) + bytes(data[:4])) is not None

    def mifare_auth(self, block: int, key: bytes, key_b: bool = False) -> bool:
        cmd = MIFARE_AUTH_B if key_b else MIFARE_AUTH_A
        return self._exchange(bytes([cmd, block]) + key + self.uid[-4:]) is not None

    def mifare_read(self, block: int) -> bytes | None:
        return self.type2_read(block)

    def reselect(self) -> bool:
        target = self.reader.list_target()
        return target is not None and target["uid"] == self.uid

    def apdu(self, command: bytes) -> bytes | None:
        return self._exchange(command, timeout=2.0)


class Pn532Reader(Reader):
    chip_type = "pn532"

    def __init__(
        self,
        path: str,
        baud: int = 115200,
        keysets_for_uid: Callable[[bytes], list[KeySet]] | None = None,
    ) -> None:
        Reader.__init__(self, keysets_for_uid)
        self.path = path
        self.baud = baud
        self.port: SerialPort | UsbSerialPort | None = None
        self.chip: Pn532 | None = None
        self.firmware: str | None = None
        self.name = f"PN532 on {path}"
        self._present: bytes | None = None
        self._misses = 0
        self._failures = 0

    def open(self) -> None:
        self.port = make_port(self.path, self.baud)
        try:
            self.port.open()
            self.chip = Pn532(self.port)
            self.chip.wake()
            fw = self.chip.command(CMD_GET_FIRMWARE_VERSION, timeout=0.5)
            if len(fw) < 4 or fw[0] != 0x32:
                raise Pn532Error(f"{self.path}: not a PN532 (IC {fw[0] if fw else 0:02X})")
            self.firmware = f"{fw[1]}.{fw[2]}"
            # Few passive activation retries, so a poll without a card
            # returns in tens of milliseconds instead of blocking.
            self.chip.command(CMD_RF_CONFIGURATION, b"\x05\xff\x01\x02")
        except (SerialError, Pn532Error) as exc:
            self.close()
            raise Pn532LinkError(str(exc)) from exc
        self.name = f"PN532 v{self.firmware} on {self.path}"

    def close(self) -> None:
        if self.port is not None:
            self.port.close()
        self.port = None
        self.chip = None

    def list_target(self) -> dict[str, Any] | None:
        try:
            resp = self.chip.command(CMD_IN_LIST_PASSIVE_TARGET, b"\x01\x00", timeout=1.0)
        except Pn532Error as exc:
            # Usually no card; a PN532 that stopped answering is reopened.
            self._failures += 1
            LOGGER.debug("valvetag: PN532 list target: %s", exc)
            if self._failures >= MAX_FAILURES:
                raise Pn532LinkError(f"PN532 on {self.path} stopped answering") from exc
            return None
        self._failures = 0
        if not resp or resp[0] == 0 or len(resp) < 6:
            return None
        uid_len = resp[5]
        return {
            "atqa": bytes(resp[2:4]),
            "sak": resp[4],
            "uid": bytes(resp[6 : 6 + uid_len]),
        }

    def poll(self) -> Tag | None:
        if self.chip is None:
            raise ReaderError("PN532 is not open")
        target = self.list_target()
        if target is None:
            self._misses += 1
            if self._misses >= REMOVAL_MISSES:
                self._present = None
            return None
        self._misses = 0
        if target["uid"] == self._present:
            self._release()
            return None
        tag = self.read_card(Pn532Session(self, target))
        self._release()
        if tag is not None and not tag.incomplete:
            self._present = target["uid"]
        return tag

    def _release(self) -> None:
        with contextlib.suppress(Pn532Error):
            self.chip.command(CMD_IN_RELEASE, b"\x00", timeout=0.3)

    def describe(self) -> str:
        return self.name


def probe(path: str, baud: int = 115200) -> bool:
    """True when a PN532 answers on path."""
    reader = Pn532Reader(path, baud)
    try:
        reader.open()
        return True
    except ReaderError:
        return False
    finally:
        reader.close()
