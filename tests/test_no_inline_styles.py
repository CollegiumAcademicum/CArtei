"""Styles live in ca.css, so the CSP needs no 'unsafe-inline' for styles (CArtei#252)."""
import re
from pathlib import Path

from django.conf import settings

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates" / "app"


def test_no_style_attributes_or_blocks():
    hits = [f"{p.relative_to(TEMPLATES)}: {m.group(0)[:60]}"
            for p in TEMPLATES.rglob("*.html") if "emails" not in p.parts
            for m in re.finditer(r'\sstyle="|<style\b', p.read_text())]
    assert hits == []


def test_csp_forbids_inline_styles():
    assert "'unsafe-inline'" not in [str(s) for s in settings.SECURE_CSP["style-src"]]
