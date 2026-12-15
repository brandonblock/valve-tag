"""What differs between the firmwares this plugin runs on: how slots are read and
set, lane_data, camera defaults and status checks. Each entry file names
its platform (klipper/lanetag_klipper.py: any other Klipper printer,
qidi/lanetag_klipper.py: Qidi printers on Valve Oil; the ff_nfc.py files
beside them load installs from before v0.12)."""

from . import klipper, qidi

MODULES = {"klipper": klipper, "qidi": qidi}
CLASSES = {"klipper": klipper.KlipperPlatform, "qidi": qidi.QidiPlatform}


def make_platform(name, core, config):
    """The platform object. The other platforms' [lanetag_klipper] options are read
    too (and ignored), so one config works on every printer."""
    platform = CLASSES[name](core, config)
    for other, module in MODULES.items():
        if other != name:
            for option in module.OPTIONS:
                config.get(option, None)
    return platform
