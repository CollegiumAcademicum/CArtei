import re
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client


def test_no_inline_submit_confirms():
    # base.html's capture-phase form handler POSTs before an inline onsubmit
    # confirm() runs, so "Abbrechen" wouldn't cancel. Use data-confirm instead.
    offenders = [
        str(p) for p in Path("app/templates").rglob("*.html")
        if "onsubmit=" in p.read_text()
    ]
    assert offenders == []


def test_no_inline_event_handlers():
    # The CSP (settings.SECURE_CSP) blocks inline on*= handlers; use data-*
    # attributes wired in app/static/app/ui.js or a nonce'd <script>.
    offenders = [
        str(p) for p in Path("app/templates").rglob("*.html")
        if re.search(r"\son[a-z]+=", p.read_text())
    ]
    assert offenders == []


def test_inline_scripts_carry_csp_nonce():
    # An inline <script> without the nonce is blocked by the CSP.
    offenders = [
        str(p) for p in Path("app/templates").rglob("*.html")
        for tag in re.findall(r"<script\b[^>]*>", p.read_text(), re.IGNORECASE)
        if "src=" not in tag and 'nonce="{{ csp_nonce }}"' not in tag
    ]
    assert offenders == []


@pytest.mark.django_db
def test_navbar_has_burger_for_authenticated_user():
    c = Client()
    c.force_login(User.objects.create_user(username="nav"))
    html = c.get("/dashboard/").content.decode()
    assert "data-navbar-burger" in html
    assert 'aria-controls="ca-navbar-menu"' in html
    assert 'id="ca-navbar-menu"' in html


def test_burger_toggle_wired_in_ui_js():
    # The navbar sits outside .ca-main, but the toggle must be delegated on
    # document like the other ui.js behaviors.
    js = Path("app/static/app/ui.js").read_text()
    assert "[data-navbar-burger]" in js and "is-active" in js and "aria-expanded" in js


@pytest.mark.django_db
def test_burger_is_a_keyboard_focusable_button():
    # Desktop users zoomed into burger range must reach the menu by keyboard.
    c = Client()
    c.force_login(User.objects.create_user(username="kbd"))
    html = c.get("/dashboard/").content.decode()
    assert '<button type="button" class="navbar-burger"' in html


def test_dev_login_uses_bulma_navbar():
    html = Path("app/templates/app/dev_login.html").read_text()
    assert 'class="navbar ca-navbar"' in html and "navbar-brand" in html


def test_stack_table_cells_have_no_inline_padding():
    # Inline padding beats the ≤768px card rules (e.g. room reserved for the
    # top-right action buttons), so stacked cells must take it from ca.css.
    src = Path("app/templates/app/tenant_detail.html").read_text()
    assert not re.search(r'<td (data-label="[^"]*" |class="ca-stack-actions" )style="padding', src)


def test_nav_focus_keeps_ca_colours():
    # Bulma's a.navbar-item:focus/:focus-within would turn links blue on grey.
    css = Path("app/static/app/ca.css").read_text()
    assert ".ca-navbar a.navbar-item:focus" in css and ".ca-navbar a.navbar-item:focus-within" in css


def test_card_tables_only_scroll_below_600px():
    # display:block on Bulma tables breaks is-fullwidth; keep that fallback to
    # phones so admin tables still span the card on 601–768px tablets.
    css = Path("app/static/app/ca.css").read_text()
    rule = ".ca-card .table { display: block"
    assert css.count(rule) == 1
    assert "@media (max-width: 600px) {\n  " + rule in css


@pytest.mark.django_db
def test_messages_render_as_closable_toasts(client):
    from django.contrib.auth.models import Group, User
    from app.models import Tenant
    p = Tenant.objects.create(first_name="Max", last_name="Muster", email="toast@x.de", intranet_username="toast")
    u = User.objects.create_user(username="toast_admin", password="x")
    u.groups.add(Group.objects.get_or_create(name="admins")[0])
    client.force_login(u)
    html = client.post("/admin/geschaeftsfuehrung/", {"kind": "gf", "tenant": p.pk, "starts_on": "2025-01-01"},
                       follow=True).content.decode()
    toasts = html[html.index('<div class="ca-messages"'):]
    assert 'class="ca-message success"' in toasts and "data-message-close" in toasts
    assert "function fadeToasts" in html  # success/info fade, errors stay


def test_confirmations_use_the_shared_dialog():
    # #205: data-confirm opens base.html's #ca-confirm dialog; no native confirm()/alert-style pop-ups.
    base = Path("app/templates/app/base.html").read_text()
    assert 'id="ca-confirm"' in base and "askConfirm(f, e.submitter)" in base
    offenders = [
        str(p) for p in [*Path("app/templates").rglob("*.html"), *Path("app/static/app").glob("*.js")]
        if re.search(r"(?<![\w.])confirm\(", p.read_text())
    ]
    assert offenders == []


def test_destructive_buttons_are_confirmed():
    # #206: a red .ca-button-danger submit sits in a data-confirm form or inside a
    # type-to-confirm <dialog>; and there are only two sizes (no ca-button-xs).
    unconfirmed = []
    for p in Path("app/templates").rglob("*.html"):
        s = p.read_text()
        assert "ca-button-xs" not in s, p
        for m in re.finditer(r'<button type="submit" class="[^"]*ca-button-danger', s):
            before = s[: m.start()]
            form = before[before.rfind("<form") :]
            in_dialog = before.rfind("<dialog") > before.rfind("</dialog>")
            if "data-confirm=" not in form.split(">", 1)[0] and not in_dialog:
                unconfirmed.append(f"{p}:{s.count(chr(10), 0, m.start()) + 1}")
    assert unconfirmed == []


def test_editing_patterns():
    # #207: records show an always-visible "✎ Bearbeiten"; new records sit behind "+ …";
    # forms show Speichern/Zurücksetzen only once dirty.
    css = Path("app/static/app/ca.css").read_text()
    assert ".ca-room-assignment:hover .ca-room-edit-btn" not in css
    damages = Path("app/templates/app/_damages.html").read_text()
    assert '<details class="ca-collapse ca-damage-add-toggle">' in damages and "data-close-details" in damages
    wg = Path("app/templates/app/wg_detail.html").read_text()
    assert "data-dirty-form" in wg and 'class="ca-dirty-actions"' in wg
    assert "data-dirty-form" in Path("app/static/app/ui.js").read_text()


def test_one_unsaved_changes_indicator():
    # #208: every .is-dirty uses the same teal bar; the old yellow variants are gone, and
    # each page with Speichern/Zurücksetzen-on-change says "Ungespeicherte Änderungen".
    css = Path("app/static/app/ca.css").read_text()
    assert "#f5c518" not in css and ".is-dirty .ca-dirty-note" in css
    for name in ["tenant_detail.html", "abfragen/ag_edit.html", "_room_assignment_edit.html"]:
        assert 'class="ca-dirty-note"' in Path("app/templates/app", name).read_text(), name


def test_filters_apply_without_a_button():
    # #209: filter forms submit on change (data-autosubmit, ui.js); no Anzeigen/Filtern/Anwenden buttons.
    for name in ["wg_list.html", "wg_detail.html", "tenant_list.html", "admin/audit_log.html"]:
        s = Path("app/templates/app", name).read_text()
        for form in re.findall(r'<form method="get".*?</form>', s, flags=re.S):
            assert 'type="submit"' not in form, name
            assert "data-autosubmit" in form, name


def test_one_date_format():
    # #210: dates show as ISO 8601 (Y-m-d, timestamps Y-m-d H:i), also where a template prints a bare date.
    import datetime
    from django.utils import formats, translation

    shown = [
        (str(p), m) for p in Path("app/templates").rglob("*.html")
        for m in re.findall(r'\|date:["\']d\.m\.Y[^"\']*["\']', p.read_text())
    ]
    assert shown == []
    for lang in ["de", "en"]:
        with translation.override(lang):
            assert formats.date_format(datetime.date(2026, 12, 2)) == "2026-12-02"
            assert formats.date_format(datetime.datetime(2026, 12, 2, 14, 30), "DATETIME_FORMAT") == "2026-12-02 14:30"


def test_one_notes_component():
    # #211: every notes panel and toggle comes from _notes.html / _notes_toggle.html.
    for p in Path("app/templates").rglob("*.html"):
        if p.name in ("_notes.html", "_notes_toggle.html"):
            continue
        s = p.read_text()
        assert 'class="ca-notes-panel' not in s and 'class="ca-notes-toggle' not in s, p
        assert "note_add" not in s, p
    for name, n in [("tenant_detail.html", 2), ("_room_assignment_edit.html", 1)]:
        s = Path("app/templates/app", name).read_text()
        assert s.count('{% include "app/_notes.html"') == n and s.count('{% include "app/_notes_toggle.html"') == n, name


def test_one_collapsible_pattern():
    # #212: every app <details> is a .ca-collapse (CSS draws the ▸/▾ chevron); the landing
    # page keeps its own toggles. No hand-typed ▾ in summaries.
    for p in Path("app/templates").rglob("*.html"):
        if p.name == "landing.html":
            continue
        s = "\n".join(line for line in p.read_text().splitlines() if "//" not in line)  # skip JS comments
        for tag in re.findall(r"<details\b[^>]*>", s):
            assert "ca-collapse" in tag, (p, tag)
        assert not re.search(r"▾\s*</summary>|▾\n\s*</summary>", s), p
    assert ".ca-collapse > summary:not(.ca-no-chevron)::before" in Path("app/static/app/ca.css").read_text()


def test_gender_neutral_wording():
    # #213: no gender star/colon in the UI; gender-neutral words (Bewohnende, Mietende, Person), else generic feminine.
    # Documents and emails are reviewed separately.
    sources = [
        p for p in [*Path("app/templates").rglob("*.html"), *Path("app").rglob("*.py")]
        if not {"emails", "documents"} & set(p.parts)
    ]
    offenders = [
        (str(p), m) for p in sources
        for m in re.findall(r"\b\w+[a-zäöü][*:](?:in|innen|r|n)\b", p.read_text())
    ]
    assert offenders == []


def test_one_icon_set():
    # #214: text symbols in the text colour, no colour emoji (they render per OS and ignore the CA colours).
    # ⚠ only with U+FE0E, which forces its text form.
    offenders = [
        (str(p), m) for p in [*Path("app/templates").rglob("*.html"), *Path("app/static/app").glob("*.*")]
        if p.suffix in {".html", ".js", ".css"}
        for m in re.findall(r"[\U0001F000-\U0001FAFF✅⬜️]|⚠(?!︎)", p.read_text())
    ]
    assert offenders == []
