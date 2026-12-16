"""NFC/RFID filament tags on Qidi printers running Valve Oil: scan a
spool's tag, write slot 16, and bind the Spoolman spool.

Everything in this package uses only the Python standard library and stays
compatible with Python 3.8. Readers are reached through termios (USB-serial
bridges) and raw usbfs ioctls (CCID readers, and serial chips without a
kernel driver), so no pyserial, libusb, pcscd or pyscard is needed.
Firmware specifics live in platforms/.
"""

__version__ = "0.12.1"
