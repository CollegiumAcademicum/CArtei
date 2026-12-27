"""Shared restrictions for every user file upload (enrollment proofs and documents).

The template `accept="..."` attribute is client-side only and trivially bypassed,
so the extension whitelist and matching magic bytes are enforced here on the server.
"""
from django.utils.translation import gettext

MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10 MB
# Strictly pair each allowed extension with its required file signature so a
# mismatched file (e.g. PNG bytes uploaded with a .pdf filename) is rejected.
ALLOWED_TYPE_MAGIC = {
    ".pdf": b"%PDF",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".png": b"\x89PNG\r\n\x1a\n",
}
ALLOWED_UPLOAD_EXTENSIONS = tuple(ALLOWED_TYPE_MAGIC)
ALLOWED_MAGIC = tuple(dict.fromkeys(ALLOWED_TYPE_MAGIC.values()))


def upload_error(f):
    """German error message if the upload violates size/type limits, else None."""
    if f.size > MAX_UPLOAD_SIZE:
        return gettext("Die Datei ist zu groß (max. 10 MB).")
    lower_name = f.name.lower()
    expected_magic = next(
        (magic for ext, magic in ALLOWED_TYPE_MAGIC.items() if lower_name.endswith(ext)),
        None,
    )
    if expected_magic is None:
        return gettext("Ungültiger Dateityp (erlaubt: PDF, JPG, PNG).")
    # Content sniffing: a renamed or cross-type file must not slip past the
    # extension check. Read the header, then rewind so the view can still .read().
    head = f.read(8)
    f.seek(0)
    if not head.startswith(expected_magic):
        return gettext("Dateiinhalt passt nicht zum Dateityp (erlaubt: PDF, JPG, PNG).")
    return None
