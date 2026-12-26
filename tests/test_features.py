"""Feature switches (CARTEI_FEATURES): a part that is off is 404 and linked nowhere."""
import uuid
from datetime import date, timedelta

import pytest
from django.contrib.auth.models import Group, User
from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse

import app.urls
import cartei.urls
from app import ldap_utils
from app.features import CORE_URLS, FEATURES, URL_FEATURES, feature_on, parse_features
from app.models import WG, Building, Room, Tenant, TenantRoomAssignment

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
