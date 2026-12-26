"""Feature switches (CARTEI_FEATURES): a part that is off is 404 and linked nowhere."""
import html
import re
import uuid
from datetime import date, timedelta

import pytest
from django.contrib.auth.models import Group, User
from django.core.exceptions import ImproperlyConfigured
from django.urls import resolve, reverse
from django.utils import timezone

import app.urls
import cartei.urls
from app import ldap_utils
from app.forms import TenantRoomAssignmentForm
from app.features import CORE_URLS, FEATURES, URL_FEATURES, feature_on, parse_features
from app.models import (
    WG, AGAbfrage, AGAbfrageResult, Building, EntityHistory, Room, RoomDamage, Tenant, TenantRoomAssignment,
)
from app.tenant_access import can_edit, can_see, document_readers, visible_fields

LIVE = frozenset({"ag_selfservice", "ag_overview"})  # what prod starts with


def test_parse():
    assert parse_features("") == frozenset()
    assert parse_features("all") == frozenset(FEATURES)
    assert parse_features(" ag_selfservice, ag_overview ") == {"ag_selfservice", "ag_overview"}


@pytest.mark.parametrize("raw, named", [("ag_overveiw", "ag_overveiw"), ("deposit", "tenants"), ("tenants", "rooms")])
def test_bad_setting_stops_the_app(raw, named):
    with pytest.raises(ImproperlyConfigured, match=named):
        parse_features(raw)


def test_unknown_name_in_code_is_an_error():
    with pytest.raises(KeyError):
        feature_on("nope")


# --- URLs ---------------------------------------------------------------------

@pytest.fixture
def live_only(settings):
    settings.CARTEI_FEATURES = LIVE


@pytest.fixture
def resident(db, monkeypatch):
    """lea_test: lives in a room, profile setup never done, member of nothing."""
    monkeypatch.setattr(ldap_utils, "list_working_groups", lambda: [
        {"cn": "ag.garten", "description": "AG Garten", "members": [
            {"username": "lea_test", "first_name": "Lea", "last_name": "Test", "email": "", "uuid": "", "manager": False}]}])
    tenant = Tenant.objects.create(first_name="Lea", last_name="Test", email="lea@example.com",
                                   intranet_username="lea_test", intranet_uuid=uuid.uuid4())
    room = Room.objects.create(name="1.1a", size_sqm=12, wg=WG.objects.create(name="1.1", building=Building.objects.create(name="Neubau")))
    TenantRoomAssignment.objects.create(tenant=tenant, room=room, moved_in=date.today() - timedelta(days=30))
    return tenant


def _login(client, *groups):
    user, _ = User.objects.get_or_create(username="lea_test")
    for g in groups:
        user.groups.add(Group.objects.get_or_create(name=g)[0])
    client.force_login(user)


def _url(name):
    """Any URL of that name; ids are 1, texts are "x"."""
    pattern = next(p for p in app.urls.urlpatterns if p.name == name)
    return reverse(name, kwargs={k: 1 if type(c).__name__ == "IntConverter" else "x"
                                 for k, c in pattern.pattern.converters.items()})


def test_every_url_has_exactly_one_owner():
    names = {p.name for m in (app.urls, cartei.urls) for p in m.urlpatterns if getattr(p, "name", None)}
    assert names - {"dev_login"} == (set(URL_FEATURES) | CORE_URLS) - {"dev_login"}
    assert not set(URL_FEATURES) & CORE_URLS
    assert set(URL_FEATURES.values()) == set(FEATURES) - {"statistics"}


@pytest.mark.django_db
@pytest.mark.parametrize("name", sorted(URL_FEATURES))
def test_off_is_404_even_for_admins(client, live_only, name):
    # Logged out, a view that is reached redirects to the login or answers 405, never 404.
    assert (client.get(_url(name)).status_code == 404) is (URL_FEATURES[name] not in LIVE)
    if URL_FEATURES[name] not in LIVE:
        _login(client, "admins")
        assert client.get(_url(name)).status_code == 404
        assert client.post(_url(name)).status_code == 404


def test_post_from_an_old_tab_saves_nothing(client, resident, live_only):
    _login(client, "admins")
    r = client.post(reverse("tenant_detail", args=[resident.pk]), {"section": "personal", "phone": "123"})
    resident.refresh_from_db()
    assert r.status_code == 404 and not resident.phone


@pytest.mark.parametrize("name", ["dashboard", "ag_overview", "admin_portal", "audit_log", "permission_matrix",
                                  "session_management", "landing", "version"])
def test_live_parts_work(client, resident, live_only, name):
    _login(client, "admins")
    assert client.get(reverse(name)).status_code == 200


def test_profile_setup_is_only_forced_when_on(client, resident, settings):
    _login(client)
    assert client.get(reverse("dashboard")).status_code == 302
    settings.CARTEI_FEATURES = LIVE
    assert client.get(reverse("dashboard")).status_code == 200


# --- links and sections inside other pages ------------------------------------

@pytest.fixture
def page_data(resident):
    """Something on every page, so that every link is rendered."""
    Tenant.objects.filter(pk=resident.pk).update(profile_setup_completed_at=timezone.now())
    a = TenantRoomAssignment.objects.get()
    survey = AGAbfrage.objects.create(date=date.today(), ends_at=date.today() + timedelta(days=9),
                                      grace_ends_at=date.today() + timedelta(days=19))
    AGAbfrageResult.objects.create(abfrage=survey, ag_name="ag.garten", tenant=resident, status="aktiv")
    RoomDamage.objects.create(room=a.room, line="BODEN_FLECKEN", note="Kratzer im Boden", created_at=timezone.now(), created_by=resident)
    EntityHistory.objects.create(entity_type="tenant", entity_id=resident.pk, changed_at=timezone.now(),
                                 changed_by="x", change_source="HUMAN", snapshot={"id": resident.pk})
    return {
        "dashboard": "", "landing": "", "ag_overview": "", "admin_portal": "", "audit_log": "", "permission_matrix": "",
        "session_management": "", "tenant_list": "?residents=all", "tenant_create": "", "wg_list": "", "document_list": "",
        "abfragen_list": "", "abfrage_new": "", "deposit_tariffs": "", "geschaeftsfuehrung": "", "uebergabe_start": f"?room={a.room_id}",
        "tenant_detail": resident.pk, "wg_detail": a.room.wg_id, "abfrage_detail": survey.pk, "abfrage_tenants": survey.pk,
        "deposit_detail": a.pk,
    }


def _on(name):
    return name in CORE_URLS or feature_on(URL_FEATURES[name])


def _check_pages(client, pages):
    """Every page that is on answers 200 (403 without the right) and links only to parts that are on."""
    checked = 0
    for name, arg in pages.items():
        if not _on(name):
            continue
        url = reverse(name) + arg if isinstance(arg, str) else reverse(name, args=[arg])
        r = client.get(url, follow=True)
        assert r.status_code in (200, 403), url
        for link in re.findall(r'(?:href|action|src|data-[a-z-]*url)="(/[^"?#]*)', r.content.decode()):
            if link.startswith("/static/"):
                continue
            target = resolve(html.unescape(link)).url_name
            assert target is None or _on(target), f"{url} links to {link}"
            checked += 1
    assert checked


def _without(off):
    """Everything on except `off` and whatever needs it."""
    on = set(FEATURES) - {off}
    while broken := {f for f in on if FEATURES[f] - on}:
        on -= broken
    return frozenset(on)


@pytest.mark.parametrize("groups", [["admins"], [], ["cartei_gmbh"], ["ag.mietverwaltung"], ["gr.cluster"]])
@pytest.mark.parametrize("on", [LIVE, frozenset(), *(_without(f) for f in FEATURES)], ids=["live", "none", *FEATURES])
def test_no_link_leads_to_a_part_that_is_off(client, page_data, settings, on, groups):
    settings.CARTEI_FEATURES = on
    parse_features(",".join(on))  # a combination the app would start with
    _login(client, *groups)
    _check_pages(client, page_data)


def test_dashboard_with_the_live_parts(client, page_data, live_only):
    _login(client, "admins")
    page = client.get(reverse("dashboard")).content.decode()
    assert "Meine AGs" in page and reverse("ag_overview") in page
    for text in ("FLINTA-Quote", "AG-Status", "Engagement-Abfragen", "Keine aktive Abfrage"):
        assert text not in page
    assert "FLINTA-Quote" not in client.get(reverse("admin_portal")).content.decode()


def test_overview_link_stays_without_self_service(client, page_data, settings):
    settings.CARTEI_FEATURES = frozenset({"ag_overview"})
    _login(client)
    page = client.get(reverse("dashboard")).content.decode()
    assert reverse("ag_overview") in page and "Meine AGs" not in page


def test_names_are_plain_text_without_profiles(client, page_data, live_only):
    _login(client, "admins")
    page = client.get(reverse("ag_overview")).content.decode()
    assert "Lea Test" in page and "/tenants/" not in page


def test_items_of_a_part_that_is_off_are_hidden(settings):
    settings.CARTEI_FEATURES = _without("damages")
    assert not can_see({"admin"}, "damages") and not can_edit({"werkstatt"}, "damages")
    assert "damages" not in visible_fields({"admin"})
    assert can_see({"admin"}, "enrollment_proofs") and "first_name" in visible_fields({"admin"})
    settings.CARTEI_FEATURES = _without("documents")
    assert document_readers("mietvertrag") == frozenset()


@pytest.mark.parametrize("groups", [["admins"], []])
def test_residents_see_no_damages_when_off(client, page_data, settings, groups):
    _login(client, *groups)
    pages = [reverse(n, args=[page_data[n]]) for n in ("tenant_detail", "wg_detail")]
    assert all("Kratzer im Boden" in client.get(p).content.decode() for p in pages)
    settings.CARTEI_FEATURES = _without("damages")
    for p in pages:
        page = client.get(p).content.decode()
        assert "Kratzer im Boden" not in page and "Schäden" not in page


def test_gmbh_members_get_403_not_a_dead_redirect(client, page_data, live_only):
    _login(client, "cartei_gmbh")
    assert client.get(reverse("admin_portal")).status_code == 403


def test_no_deposit_data_when_deposit_is_off(client, page_data, settings):
    TenantRoomAssignment.objects.update(deposit_iban="DE00 1234", deposit_amount=500)
    _login(client, "admins")
    pages = [reverse(n, args=[page_data[n]]) for n in ("tenant_detail", "wg_detail")]
    assert all("DE00 1234" in client.get(p).content.decode() for p in pages)
    settings.CARTEI_FEATURES = _without("deposit")
    for p in pages:
        page = client.get(p).content.decode()
        assert "DE00 1234" not in page and "Kaution" not in page
    # saving the rest of the assignment keeps the stored values
    a = TenantRoomAssignment.objects.get()
    form = TenantRoomAssignmentForm({"room": a.room_id, "moved_in": a.moved_in, "deposit_iban": "neu"}, instance=a)
    assert form.is_valid(), form.errors
    form.save()
    a.refresh_from_db()
    assert (a.deposit_iban, a.deposit_amount) == ("DE00 1234", 500)


def test_engagement_section_makes_no_claim_when_off(client, page_data, settings):
    settings.CARTEI_FEATURES = _without("abfragen")
    _login(client, "admins")
    page = client.get(reverse("tenant_detail", args=[page_data["tenant_detail"]])).content.decode()
    assert 'id="cluster-notes"' in page and "Kein Engagement erfasst" not in page


def test_overview_hint_only_with_self_service(client, page_data, settings):
    _login(client)
    assert "„Meine AGs“" in client.get(reverse("ag_overview")).content.decode()
    settings.CARTEI_FEATURES = frozenset({"ag_overview"})
    page = client.get(reverse("ag_overview")).content.decode()
    assert "„Meine AGs“" not in page and "★ verwaltet die Gruppe." in page
