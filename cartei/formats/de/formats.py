# One date format across the UI, German and English alike: ISO 8601 (#210),
# 2026-12-02 and 2026-12-02 14:30. Only display formats; input parsing keeps
# Django's locale defaults.
DATE_FORMAT = SHORT_DATE_FORMAT = "Y-m-d"
DATETIME_FORMAT = SHORT_DATETIME_FORMAT = "Y-m-d H:i"
