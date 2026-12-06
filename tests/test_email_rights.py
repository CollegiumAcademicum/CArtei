"""Who may change a tenant's email (CArtei#230).

Account state (FreeIPA, by ipaUniqueID): active (exists; locked counts as active),
missing (never linked / deleted) or unknown (LDAP down).
- admin: always edits; written through to FreeIPA only while the account is active.
- Mietverwaltung: edits only when missing (local) or unknown (local, with a warning).
- tenant: never edits in CArtei; gets a link to the Keycloak account page.
"""
import uuid
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.utils import timezone

from app import email_rights
from app.models import Tenant

UUID = uuid.UUID("33333333-3333-3333-3333-333333333333")
LOOKUP = "app.email_rights.get_account_mail"
PUSH = "app.views._shared.set_ldap_mail"
ACTIVE = {"return_value": (True, "ipa@x.de")}
MISSING = {"return_value": (False, None)}
DOWN = {"side_effect": RuntimeError("ldap down")}


@pytest.fixture(autouse=True)
def _roles(settings):
    settings.TENANT_ROLE_GROUPS = {"mietverwaltung": ["ag.mietverwaltung"], "admin": ["admins"]}
    settings.ACCOUNT_SELF_SERVICE_URL = "https://id.test/realms/r/account/"


def _linked(**kw):
    return Tenant.objects.create(first_name="Ada", last_name="Byte", email="ipa@x.de",
                                 intranet_username="ada_byte", intranet_uuid=UUID, **kw)


def _client(username, group=None):
    c = Client()
    u = User.objects.create_user(username=username)
    if group:
        u.groups.add(Group.objects.get_or_create(name=group)[0])
    c.force_login(u)
    return c


def _post(client, t, email, **extra):
    return client.post(f"/tenants/{t.pk}/", {"section": "personal", "email": email, **extra}, follow=True)


# --- account state ------------------------------------------------------------

@pytest.mark.django_db
def test_unlinked_is_missing_without_ldap():
    t = Tenant.objects.create(first_name="No", last_name="Acc", email="no@x.de")
    with patch(LOOKUP) as lookup:
        assert email_rights.account_state(t) == email_rights.MISSING
    lookup.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize("ldap,state", [
    (ACTIVE, "active"), (MISSING, "missing"), (DOWN, "unknown"),
])
def test_account_state(ldap, state):
    with patch(LOOKUP, **ldap):
        assert email_rights.account_state(_linked()) == state


@pytest.mark.django_db
def test_active_state_refreshes_cache():
    t = _linked()
    with patch(LOOKUP, return_value=(True, "changed@x.de")):
        email_rights.account_state(t)
    t.refresh_from_db()
    assert t.email == "changed@x.de" and t.email_refreshed_at is not None


# --- tenant page: Mietverwaltung ------------------------------------------------

@pytest.mark.django_db
def test_mv_cannot_edit_active_account_email():
    t = _linked()
    mv = _client("mv", "ag.mietverwaltung")
    with patch(LOOKUP, **ACTIVE):
        page = mv.get(f"/tenants/{t.pk}/").content.decode()
        assert 'name="email"' not in page
        assert "Intranet-Account" in page  # explains where it's changed
        with patch(PUSH) as push:
            _post(mv, t, "mv@x.de")
    push.assert_not_called()
    t.refresh_from_db()
    assert t.email == "ipa@x.de"


@pytest.mark.django_db
def test_mv_edits_deleted_account_email_locally():
    t = _linked()
    mv = _client("mv", "ag.mietverwaltung")
    with patch(LOOKUP, **MISSING), patch(PUSH) as push:
        assert 'name="email"' in mv.get(f"/tenants/{t.pk}/").content.decode()
        _post(mv, t, "moved@x.de")
    push.assert_not_called()  # the account is gone: nothing to write to
    t.refresh_from_db()
    assert t.email == "moved@x.de"


@pytest.mark.django_db
def test_mv_edits_unlinked_email_locally():
    t = Tenant.objects.create(first_name="No", last_name="Acc", email="no@x.de")
    mv = _client("mv", "ag.mietverwaltung")
    with patch(LOOKUP) as lookup, patch(PUSH) as push:
        _post(mv, t, "new@x.de")
    lookup.assert_not_called()
    push.assert_not_called()
    t.refresh_from_db()
    assert t.email == "new@x.de"


@pytest.mark.django_db
def test_mv_edits_locally_with_warning_when_ldap_down():
    t = _linked()
    mv = _client("mv", "ag.mietverwaltung")
    with patch(LOOKUP, **DOWN), patch(PUSH) as push:
        assert 'name="email"' in mv.get(f"/tenants/{t.pk}/").content.decode()
        resp = _post(mv, t, "offline@x.de")
    push.assert_not_called()
    t.refresh_from_db()
    assert t.email == "offline@x.de"
    assert "nur in CArtei gespeichert" in resp.content.decode()


# --- tenant page: admin ------------------------------------------------------------

@pytest.mark.django_db
def test_admin_edits_active_account_email_with_write_through():
    t = _linked()
    admin = _client("adm", "admins")
    ipa = {"mail": "ipa@x.de"}  # fake FreeIPA: the write-through lands, later lookups see it
    with patch(LOOKUP, side_effect=lambda _: (True, ipa["mail"])), \
            patch(PUSH, side_effect=lambda uid, mail: ipa.update(mail=mail)) as push:
        assert 'name="email"' in admin.get(f"/tenants/{t.pk}/").content.decode()
        _post(admin, t, "admin@x.de", soli_miete_wunsch="0", first_name="Ada", last_name="Byte")
    push.assert_called_once_with("ada_byte", "admin@x.de")
    t.refresh_from_db()
    assert t.email == "admin@x.de"


@pytest.mark.django_db
def test_admin_edit_stays_local_when_ldap_down():
    t = _linked()
    admin = _client("adm", "admins")
    with patch(LOOKUP, **DOWN), patch(PUSH) as push:
        _post(admin, t, "admin@x.de", soli_miete_wunsch="0", first_name="Ada", last_name="Byte")
    push.assert_not_called()
    t.refresh_from_db()
    assert t.email == "admin@x.de"


# --- tenant page: the tenant themself ------------------------------------------------

@pytest.mark.django_db
@pytest.mark.parametrize("ldap", [ACTIVE, DOWN])
def test_owner_never_edits_email_and_gets_account_link(ldap):
    t = _linked(profile_setup_completed_at=timezone.now())
    owner = _client("ada_byte")
    with patch(LOOKUP, **ldap), patch(PUSH) as push:
        page = owner.get(f"/tenants/{t.pk}/").content.decode()
        assert 'name="email"' not in page
        assert 'href="https://id.test/realms/r/account/"' in page
        _post(owner, t, "self@x.de", soli_miete_wunsch="0")
    push.assert_not_called()
    t.refresh_from_db()
    assert t.email == "ipa@x.de"


# --- profile setup ---------------------------------------------------------------------

@pytest.fixture
def resident(db):
    from app.models import Building, Room, TenantRoomAssignment, WG
    t = _linked()
    room = Room.objects.create(wg=WG.objects.create(building=Building.objects.create(name="NB_ER"), name="1.01"),
                               name="1.01.1", size_sqm="10.00")
    TenantRoomAssignment.objects.create(tenant=t, room=room, moved_in=timezone.localdate())
    return t


_SETUP = {"phone": "", "mailbox_list_opt_in": "no", "is_flinta": "no", "next": ""}


@pytest.mark.django_db
def test_setup_shows_email_read_only_with_account_link(resident):
    c = _client("ada_byte")
    with patch(LOOKUP, **ACTIVE):
        page = c.get("/profile/setup/").content.decode()
    assert 'name="email"' not in page
    assert "ipa@x.de" in page and 'href="https://id.test/realms/r/account/"' in page


@pytest.mark.django_db
def test_setup_completes_without_email_field_and_ignores_posted_email(resident):
    c = _client("ada_byte")
    with patch(LOOKUP, **ACTIVE), patch(PUSH) as push:
        c.post("/profile/setup/", {**_SETUP, "email": "sneaky@x.de"})
    push.assert_not_called()
    resident.refresh_from_db()
    assert resident.profile_setup_completed_at is not None and resident.email == "ipa@x.de"


@pytest.mark.django_db
def test_setup_picks_up_email_fixed_in_account_page(resident):
    Tenant.objects.filter(pk=resident.pk).update(email="")
    c = _client("ada_byte")
    with patch(LOOKUP, return_value=(True, None)):  # still no mail in FreeIPA
        c.post("/profile/setup/", _SETUP)
    resident.refresh_from_db()
    assert resident.profile_setup_completed_at is None
    with patch(LOOKUP, return_value=(True, "fixed@x.de")):  # fixed via the account page
        c.post("/profile/setup/", _SETUP)
    resident.refresh_from_db()
    assert resident.profile_setup_completed_at is not None and resident.email == "fixed@x.de"
