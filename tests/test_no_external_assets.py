"""Pages load nothing from other origins: fonts, CSS, scripts and images are
self-hosted, so no visitor IP goes to Google, jsDelivr & co. (CArtei#248)."""
import re
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"
# Resource-loading attributes only; plain <a href="https://…"> links are fine.
EXTERNAL = re.compile(r"""<(?:script|img|iframe|source)\b[^>]*\bsrc=["']https?://|<link\b[^>]*\bhref=["']https?://""", re.I)


def test_templates_load_nothing_external():
    hits = [f"{p.relative_to(TEMPLATES)}: {m.group(0)}"
            for p in TEMPLATES.rglob("*.html") for m in EXTERNAL.finditer(p.read_text())]
    assert hits == []


def test_csp_allows_no_external_assets():
    for directive in ("style-src", "font-src", "img-src", "script-src"):
        assert not [src for src in settings.SECURE_CSP[directive] if "://" in str(src)], directive


def test_self_hosted_assets_exist():
    for path in ("app/vendor/bulma-0.9.4.min.css", "app/fonts.css", "app/logo.png", "app/logo-small.png",
                 "app/fonts/source-sans-3-latin-400-normal.woff2"):
        assert finders.find(path), path
