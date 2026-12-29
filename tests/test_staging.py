"""CARTEI_ENV=staging (banner + seed_dev_data guard) and EMAIL_FROM_NAME formatting."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse

from app.models import Tenant

ROOT = Path(__file__).resolve().parent.parent
REAL = {
    "IPA_SERVER": "ipa.example",
    "IPA_PROVISION_USER": "cartei_staging_user_management",
    "IPA_PROVISION_PASSWORD": "x",
    "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
    "DEFAULT_FROM_EMAIL": "noreply@ca-hd.de",
}


def _run_settings(**env):
    """Import cartei.settings in a fresh process: they are evaluated at import."""
    keys = [*REAL, "CARTEI_ENV", "EMAIL_FROM_NAME"]
    code = f"import json, cartei.settings as s; print(json.dumps({{k: getattr(s, k) for k in {keys}}}))"
    return subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
        env={
            "PATH": os.environ["PATH"],
            "DJANGO_SECRET_KEY": "test-production-secret-key-at-least-32-chars",
            **REAL,
            **env,
        },
    )


def test_staging_keeps_real_credentials():
    assert json.loads(_run_settings(CARTEI_ENV="staging").stdout) == {
        **REAL,
        "CARTEI_ENV": "staging",
        "EMAIL_FROM_NAME": "",
    }


def test_production_is_the_default_and_keeps_credentials():
    assert json.loads(_run_settings(CARTEI_ENV="").stdout) == {
        **REAL,
        "CARTEI_ENV": "production",
        "EMAIL_FROM_NAME": "",
    }


def test_email_from_name_formats_sender():
    out = json.loads(_run_settings(EMAIL_FROM_NAME="CArtei- STAGING").stdout)
    assert out["EMAIL_FROM_NAME"] == "CArtei- STAGING"
    assert out["DEFAULT_FROM_EMAIL"] == "CArtei- STAGING <noreply@ca-hd.de>"


def test_email_from_name_replaces_existing_display_name():
    out = json.loads(
        _run_settings(
            DEFAULT_FROM_EMAIL="Old Name <noreply@ca-hd.de>",
            EMAIL_FROM_NAME="CArtei- STAGING",
        ).stdout
    )
    assert out["DEFAULT_FROM_EMAIL"] == "CArtei- STAGING <noreply@ca-hd.de>"


def test_unknown_env_refuses_to_start():
    r = _run_settings(CARTEI_ENV="stagin")
    assert r.returncode != 0 and "ImproperlyConfigured: CARTEI_ENV" in r.stderr


@pytest.mark.parametrize("bad_key", ["CHANGE_ME", "too-short-key"])
def test_weak_secret_key_refuses_to_start(bad_key):
    r = _run_settings(DJANGO_SECRET_KEY=bad_key)
    assert r.returncode != 0 and "ImproperlyConfigured: DJANGO_SECRET_KEY" in r.stderr


@pytest.fixture
def admin(client, db):
    Tenant.objects.create(
        first_name="Lea", last_name="Test", email="lea@example.com",
        intranet_username="lea_test", intranet_uuid="00000000-0000-0000-0000-000000000201",
    )
    user = User.objects.create_user(username="lea_test", password="x")
    user.groups.add(Group.objects.get_or_create(name="admins")[0])
    client.force_login(user)
    return user


@pytest.mark.parametrize("env, shown", [("staging", True), ("production", False)])
def test_bar_only_on_staging(client, admin, settings, env, shown):
    settings.CARTEI_ENV = env
    for page in ("dashboard", "landing"):
        assert ('class="ca-staging-bar"' in client.get(reverse(page)).content.decode()) is shown
