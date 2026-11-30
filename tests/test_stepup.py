import time
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse

import pytest
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import RequestFactory
from django.urls import reverse

from app import stepup
from app.models import Tenant

pytestmark = pytest.mark.django_db

UUID = "00000000-0000-0000-0000-000000000501"


@pytest.fixture
def granter(client):
    Tenant.objects.create(first_name="G", last_name="R", email="g@example.com",
                          intranet_username="gr_step", intranet_uuid=UUID)
    client.force_login(User.objects.create_user(username="gr_step", password="x"))
    return client


def _start(client, nxt="/tenants/1/#section-documents"):
    r = client.get(reverse("stepup_start"), {"next": nxt})
    return r, parse_qs(urlparse(r["Location"]).query)


def _claims(**over):
    return {"aud": "cartei-stepup", "iss": "https://kc.test/realms/test",
            "auth_time": int(time.time()), "ipaUniqueID": UUID, "preferred_username": "gr_step"} | over


@pytest.fixture
def keycloak(monkeypatch):
    """Token endpoint + id_token verification; returns the claims to hand out."""
    state = {"claims": _claims(), "posted": None}

    def post(url, data, timeout):
        state["posted"] = data
        return Mock(ok=True, json=lambda: {"id_token": "tok"})

    def verify(self, token, nonce):
        state["nonce"] = nonce
        return state["claims"]

    monkeypatch.setattr("app.stepup.requests.post", post)
    monkeypatch.setattr("app.auth.KeycloakOIDCBackend.verify_token", verify)
    return state


def _callback(client, q, **over):
    return client.get(reverse("stepup_callback"), {"state": q["state"][0], "code": "c0de"} | over)


def test_start_asks_dedicated_client_with_pkce(granter):
    r, q = _start(granter)
    assert r["Location"].startswith("https://kc.test/realms/test/protocol/openid-connect/auth?")
    assert q["client_id"] == ["cartei-stepup"] and q["prompt"] == ["login"]
    assert q["redirect_uri"] == ["http://testserver/stepup/callback/"]
    assert q["code_challenge_method"] == ["S256"] and "acr_values" not in q
    flow = granter.session[stepup._FLOW_KEY]
    assert flow["next"] == "/tenants/1/#section-documents" and q["state"] == [flow["state"]]


def test_start_drops_foreign_next(granter):
    _start(granter, nxt="https://evil.example/")
    assert granter.session[stepup._FLOW_KEY]["next"] == "/"


def test_callback_records_passkey_login(granter, keycloak):
    _, q = _start(granter)
    flow = granter.session[stepup._FLOW_KEY]
    r = _callback(granter, q)
    assert r["Location"] == "/tenants/1/#section-documents"
    assert granter.session[stepup.SESSION_KEY] == keycloak["claims"]["auth_time"]
    assert keycloak["nonce"] == flow["nonce"]
    assert keycloak["posted"]["client_id"] == "cartei-stepup"
    assert keycloak["posted"]["code_verifier"] == flow["verifier"]
    assert stepup._FLOW_KEY not in granter.session  # one use only


@pytest.mark.parametrize("bad", [
    {"ipaUniqueID": "00000000-0000-0000-0000-000000000999"},  # someone else's passkey
    {"aud": "cartei"},                                        # token for another client
    {"iss": "https://evil.example/realms/test"},
    {"auth_time": None},
])
def test_callback_rejects_bad_tokens(granter, keycloak, bad):
    keycloak["claims"] = _claims(**bad)
    _, q = _start(granter)
    _callback(granter, q)
    assert stepup.SESSION_KEY not in granter.session


def test_callback_rejects_wrong_state_and_replay(granter, keycloak):
    _, q = _start(granter)
    _callback(granter, q, state="forged")
    assert stepup.SESSION_KEY not in granter.session
    _callback(granter, q)  # the flow was consumed by the forged attempt
    assert stepup.SESSION_KEY not in granter.session


def test_callback_cancelled_by_user(granter, keycloak):
    _, q = _start(granter)
    r = granter.get(reverse("stepup_callback"), {"state": q["state"][0], "error": "access_denied"})
    assert stepup.SESSION_KEY not in granter.session
    assert "abgebrochen" in [str(m) for m in get_messages(r.wsgi_request)][0]


def test_callback_token_endpoint_failure(granter, monkeypatch):
    monkeypatch.setattr("app.stepup.requests.post", lambda *a, **k: Mock(ok=False, status_code=400))
    _, q = _start(granter)
    _callback(granter, q)
    assert stepup.SESSION_KEY not in granter.session


def test_step_up_needs_login(client):
    assert client.get(reverse("stepup_start"))["Location"].startswith("/login/")


def test_is_fresh_window(client, settings):
    req = RequestFactory().get("/")
    req.session = client.session
    assert not stepup.is_fresh(req)
    req.session[stepup.SESSION_KEY] = int(time.time()) - 60
    assert stepup.is_fresh(req)
    req.session[stepup.SESSION_KEY] = int(time.time()) - settings.STEPUP_MAX_AGE_SECONDS - 1
    assert not stepup.is_fresh(req)
    req.session[stepup.SESSION_KEY] = int(time.time()) + 600  # clock skew / forged future
    assert not stepup.is_fresh(req)
