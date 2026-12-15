"""The plugin's names.

Up to v0.11 the Klipper section, module, object and endpoints were ff_nfc.
v0.12.0 renamed them lanetag_klipper. The old name is still read where an
older install left it (sections, endpoints, lane_data keys,
save_variables), and each platform moves its own install over once
(migrate_name in platforms/)."""

NAME = "lanetag_klipper"
LEGACY_NAMES = ("ff_nfc",)
# The plugin's webhooks endpoints answer under both prefixes: LaneTag
# Station Wi-Fi firmware before the rename calls /printer/ff_nfc/<name>.
ENDPOINT_PREFIXES = (NAME, "ff_nfc")
