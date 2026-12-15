"""What differs between the firmwares this plugin runs on: how slots are read and
set, lane_data, camera defaults and status checks. The entry file names
its platform (qidi/lanetag_klipper.py: Qidi printers on Valve Oil; the
generic klipper platform has no entry file of its own anymore - it remains
as the base class qidi extends, and load_config accepts "klipper")."""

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
