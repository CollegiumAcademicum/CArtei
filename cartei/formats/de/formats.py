# One date format across the UI, German and English alike (#210): 02.12.2026 and
# 02.12.2026 14:30. Only display formats; input parsing keeps Django's locale defaults.
DATE_FORMAT = SHORT_DATE_FORMAT = "d.m.Y"
DATETIME_FORMAT = SHORT_DATETIME_FORMAT = "d.m.Y H:i"
