import time
from urllib.parse import parse_qs, urlparse

import pytest
from django.test import RequestFactory
from django.urls import reverse

from app import stepup

pytestmark = pytest.mark.django_db


@pytest.fixture
def request_with_session(client):
    req = RequestFactory().get("/")
    req.session = client.session
    return req


def test_record_only_at_passkey_level(request_with_session, settings):
    settings.OIDC_STEPUP_ACR = "passkey"
    now = int(time.time())
    stepup.record(request_with_session, {"acr": "1", "auth_time": now})  # silent re-check / password
    assert stepup.SESSION_KEY not in request_with_session.session
    stepup.record(request_with_session, {"acr": "passkey"})  # no auth_time
    assert stepup.SESSION_KEY not in request_with_session.session
    stepup.record(request_with_session, {"acr": "passkey", "auth_time": now})
    assert request_with_session.session[stepup.SESSION_KEY] == now


def test_is_fresh_window(request_with_session, settings):
    settings.CARTEI_STEPUP_DEV_BYPASS = False
    assert not stepup.is_fresh(request_with_session)
    request_with_session.session[stepup.SESSION_KEY] = int(time.time()) - 60
    assert stepup.is_fresh(request_with_session)
    request_with_session.session[stepup.SESSION_KEY] = int(time.time()) - settings.STEPUP_MAX_AGE_SECONDS - 1
    assert not stepup.is_fresh(request_with_session)
    request_with_session.session[stepup.SESSION_KEY] = int(time.time()) + 600  # clock skew / forged future
    assert not stepup.is_fresh(request_with_session)


def test_stepup_login_requests_passkey_level(client, settings):
    settings.OIDC_STEPUP_ACR = "passkey"
    r = client.get(reverse("stepup_login"), {"next": "/tenants/1/#section-documents"})
    assert r.status_code == 302
    q = parse_qs(urlparse(r["Location"]).query)
    assert q["acr_values"] == ["passkey"]
    assert "max_age" not in q  # would force password + OTP again, not just the passkey
    assert client.session["oidc_login_next"] == "/tenants/1/#section-documents"


def test_backend_records_step_up(monkeypatch, request_with_session):
    from app.auth import KeycloakOIDCBackend
    claims = {"ipaUniqueID": "00000000-0000-0000-0000-000000000401", "preferred_username": "stepper",
              "groups": ["clearance"], "email": "s@example.com"}
    backend = KeycloakOIDCBackend()
    backend.request = request_with_session
    monkeypatch.setattr(backend, "get_userinfo", lambda *a: claims)
    now = int(time.time())
    backend.get_or_create_user("at", "it", {"acr": "passkey", "auth_time": now})
    assert request_with_session.session[stepup.SESSION_KEY] == now
