"""The plugin's names.

The plugin began as ff_nfc (up to lanetag-klipper v0.11), was renamed
lanetag_klipper in v0.12.0, and this fork carries the valvetag name. The
old names are still read where an older install left them (sections,
lane_data keys, save_variables), and each platform moves its own install
over once (migrate_name in platforms/).

LOGGER_NAME is the log channel, deliberately not derived from NAME: log
lines are a surface macros and scrapers may already match on."""

NAME = "valvetag"
LEGACY_NAMES = ("ff_nfc", "lanetag_klipper")
LOGGER_NAME = "lanetag"
