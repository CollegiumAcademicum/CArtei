"""CARTEI_ENV=staging: the app itself makes sure nothing reaches real people or accounts."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from app import ldap_utils
from app.auth import sync_user_groups
from app.middleware import IMPERSONATION_GROUP
from app.models import AGMembershipEvent, Tenant, VertraulichkeitserklaerungDocument

ROOT = Path(__file__).resolve().parent.parent
REAL = {"IPA_SERVER": "ipa.example", "IPA_PROVISION_USER": "u", "IPA_PROVISION_PASSWORD": "x",
        "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend"}


def _run_settings(**env):
    """Import cartei.settings in a fresh process: they are evaluated at import."""
    code = f"import json, cartei.settings as s; print(json.dumps({{k: getattr(s, k) for k in {[*REAL, 'CARTEI_ENV']}}}))"
    return subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
        env={
            "PATH": os.environ["PATH"],
            "DJANGO_SECRET_KEY": "test-production-secret-key-at-least-32-chars",
            **REAL,
            **env,
        },
    )


def test_staging_overrides_real_credentials():
    assert json.loads(_run_settings(CARTEI_ENV="staging").stdout) == {
        "CARTEI_ENV": "staging", "EMAIL_BACKEND": "django.core.mail.backends.dummy.EmailBackend",
        "IPA_SERVER": "", "IPA_PROVISION_USER": "", "IPA_PROVISION_PASSWORD": ""}


def test_production_is_the_default_and_keeps_credentials():
    assert json.loads(_run_settings(CARTEI_ENV="").stdout) == {**REAL, "CARTEI_ENV": "production"}


def test_unknown_env_refuses_to_start():
    r = _run_settings(CARTEI_ENV="stagin")
    assert r.returncode != 0 and "ImproperlyConfigured: CARTEI_ENV" in r.stderr


@pytest.mark.parametrize("bad_key", ["CHANGE_ME", "too-short-key"])
def test_weak_secret_key_refuses_to_start(bad_key):
    r = _run_settings(DJANGO_SECRET_KEY=bad_key)
    assert r.returncode != 0 and "ImproperlyConfigured: DJANGO_SECRET_KEY" in r.stderr


@pytest.fixture
def staging(settings):
    settings.CARTEI_ENV = "staging"
    settings.IPA_SERVER = "ipa.example"


@pytest.fixture
def admin(client, db):
    Tenant.objects.create(first_name="Lea", last_name="Test", email="lea@example.com", intranet_username="lea_test",
                          intranet_uuid="00000000-0000-0000-0000-000000000201")
    user = User.objects.create_user(username="lea_test", password="x")
    user.groups.add(Group.objects.get_or_create(name="admins")[0])
    client.force_login(user)
    return user


def test_ipa_client_refuses_even_with_a_server(staging):
    with pytest.raises(ldap_utils.FreeIPADisabled, match="Staging"):
        ldap_utils._ipa_client()


def test_ldap_sync_refused(client, admin, staging, monkeypatch):
    monkeypatch.setattr(ldap_utils, "get_clearance_members", lambda: [
        {"username": "echt", "first_name": "Echte", "last_name": "Person", "email": "e@example.com", "uuid": ""}])
    html = client.post(reverse("sync_from_ldap"), follow=True).content.decode()
    assert not Tenant.objects.filter(intranet_username="echt").exists()
    assert "Der LDAP-Sync ist abgeschaltet" in html


@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize("action", ["join", "leave"])
def test_ag_change_says_why(client, admin, staging, monkeypatch, action, linked):
    """Demo accounts don't exist in FreeIPA, and testers have no tenant on staging."""
    def unknown(uid):
        raise LookupError(uid)
    monkeypatch.setattr(ldap_utils, "list_self_service_groups", lambda: [{"cn": "ag.garten", "description": ""}])
    monkeypatch.setattr(ldap_utils, "user_memberships", unknown)
    if not linked:
        Tenant.objects.all().delete()
    r = client.post(reverse("ag_membership"), {"group": "ag.garten", "action": action})
    assert r.status_code == 502
    assert "Staging" in r.json()["error"]
    assert not AGMembershipEvent.objects.exists()


def test_email_edit_says_why(admin, staging, monkeypatch):
    from app.views._shared import write_through_email
    monkeypatch.setattr("app.views._shared.set_ldap_mail", ldap_utils.set_ldap_mail)

    class Form:
        cleaned_data = {"email": "neu@example.com"}
        errors = {}

        def add_error(self, field, msg):
            self.errors[field] = str(msg)

    form = Form()
    assert write_through_email(form, Tenant.objects.get()) is False
    assert "Staging" in form.errors["email"]


@pytest.mark.parametrize("env, shown", [("staging", True), ("production", False)])
def test_bar_only_on_staging(client, admin, settings, env, shown):
    settings.CARTEI_ENV = env
    for page in ("dashboard", "landing"):
        assert ('class="ca-staging-bar"' in client.get(reverse(page)).content.decode()) is shown


def test_clearance_grant_says_why_before_the_passkey(client, admin, staging, monkeypatch):
    admin.groups.add(Group.objects.get_or_create(name="cartei_grant_clearance")[0])
    tenant = Tenant.objects.get()
    doc = VertraulichkeitserklaerungDocument.objects.create(
        tenant=tenant, file_name="ve.pdf", file_data=b"x", uploaded_by=tenant, uploaded_at=timezone.now(),
        signed_at=timezone.now().date())
    r = client.post(reverse("clearance_grant", args=[tenant.pk, doc.pk]), {"confirm_name": "Lea Test"}, follow=True)
    assert r.redirect_chain[0][0].startswith(tenant.get_absolute_url())
    assert "Staging" in r.content.decode().split('class="ca-messages"')[1][:600]


@pytest.mark.parametrize("env, expected", [
    ("staging", {"ag.garten", "admins", IMPERSONATION_GROUP}), ("production", {"ag.garten"})])
def test_everyone_is_admin_on_staging_only(db, settings, env, expected):
    """Whoever may log in has the clearance; on staging that is enough to try everything."""
    settings.CARTEI_ENV = env
    user = User.objects.create_user(username="tester")
    sync_user_groups(user, {"ag.garten", "confidentiality_clearance"})
    assert set(user.groups.values_list("name", flat=True)) == expected
