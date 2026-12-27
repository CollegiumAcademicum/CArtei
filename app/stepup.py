"""Passkey step-up ("sudo mode") for sensitive actions (CArtei#100).

A step-up is a separate OIDC login with the dedicated Keycloak client
OIDC_STEPUP_CLIENT_ID, whose browser flow holds only the WebAuthn passwordless
authenticator (no cookie, no password): Keycloak asks for the passkey every
time and nothing else. The callback checks that the passkey's owner is the
logged-in user and records the passkey login's auth_time; it never touches the
login session. Actions then require that passkey login to be at most
STEPUP_MAX_AGE_SECONDS old."""

import base64
import hashlib
import logging
import secrets
import time
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext

logger = logging.getLogger(__name__)

SESSION_KEY = "stepup_auth_time"
_FLOW_KEY = "stepup_flow"  # state, nonce, PKCE verifier and next of the running step-up


def is_fresh(request) -> bool:
    if settings.DEBUG and settings.CARTEI_STEPUP_DEV_BYPASS:
        return True
    auth_time = request.session.get(SESSION_KEY)
    return isinstance(auth_time, int) and 0 <= time.time() - auth_time <= settings.STEPUP_MAX_AGE_SECONDS


def _real_username(request) -> str:
    """Who is really at the keyboard: the impersonator while impersonating."""
    return (getattr(request, "impersonator", None) or request.user).username


def _redirect_uri(request) -> str:
    return request.build_absolute_uri(reverse("stepup_callback"))


@login_required
def start(request):
    """Send the user to Keycloak's passkey-only login (client cartei-stepup)."""
    if getattr(request, "impersonator", None):
        raise PermissionDenied
    next_url = request.GET.get("next") or "/"
    if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}, require_https=request.is_secure()):
        next_url = "/"
    verifier = secrets.token_urlsafe(64)
    flow = {"state": secrets.token_urlsafe(32), "nonce": secrets.token_urlsafe(32),
            "verifier": verifier, "next": next_url}
    request.session[_FLOW_KEY] = flow
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {
        "response_type": "code", "client_id": settings.OIDC_STEPUP_CLIENT_ID,
        "redirect_uri": _redirect_uri(request), "scope": "openid",
        "state": flow["state"], "nonce": flow["nonce"],
        "code_challenge": challenge, "code_challenge_method": "S256",
        "prompt": "login",
    }
    return redirect(f"{settings.OIDC_OP_AUTHORIZATION_ENDPOINT}?{urlencode(params)}")


def _verified_claims(request, code, flow) -> dict:
    """Exchange the code with the step-up client and return the id_token's claims,
    verified (signature, expiry, nonce, issuer, audience). Raises SuspiciousOperation."""
    from app.auth import KeycloakOIDCBackend

    resp = requests.post(settings.OIDC_OP_TOKEN_ENDPOINT, data={
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": _redirect_uri(request), "code_verifier": flow["verifier"],
        "client_id": settings.OIDC_STEPUP_CLIENT_ID,
        "client_secret": settings.OIDC_STEPUP_CLIENT_SECRET,
    }, timeout=10)
    if not resp.ok:
        raise SuspiciousOperation(f"token endpoint returned {resp.status_code}")
    id_token = resp.json().get("id_token")
    if not id_token:
        raise SuspiciousOperation("no id_token")
    claims = KeycloakOIDCBackend().verify_token(id_token, nonce=flow["nonce"])
    aud = claims.get("aud")
    if settings.OIDC_STEPUP_CLIENT_ID not in (aud if isinstance(aud, list) else [aud]):
        raise SuspiciousOperation(f"wrong audience {aud!r}")
    if claims.get("iss") != settings.KEYCLOAK_REALM_URL:
        raise SuspiciousOperation(f"wrong issuer {claims.get('iss')!r}")
    if not isinstance(claims.get("auth_time"), int):
        raise SuspiciousOperation("no auth_time")
    return claims


@login_required
def callback(request):
    """Keycloak returns here after the passkey. Records the step-up only if the
    passkey belongs to the logged-in user; the login session stays as it is."""
    from app.auth import UUID_CLAIM
    from app.models import Tenant

    if getattr(request, "impersonator", None):
        raise PermissionDenied
    flow = request.session.pop(_FLOW_KEY, None)  # one use only
    back = redirect(flow["next"] if flow else "/")
    state = request.GET.get("state") or ""
    if flow is None or not secrets.compare_digest(state, flow["state"]) or not request.GET.get("code"):
        messages.error(request, gettext("Passkey-Bestätigung abgebrochen oder abgelaufen."))
        return back
    try:
        claims = _verified_claims(request, request.GET["code"], flow)
    except (SuspiciousOperation, requests.RequestException, ValueError) as exc:
        logger.warning("Step-up for %s failed: %s", _real_username(request), exc)
        messages.error(request, gettext("Passkey-Bestätigung fehlgeschlagen."))
        return back
    tenant = Tenant.objects.filter(intranet_username=_real_username(request)).first()
    claim_uuid = claims.get(UUID_CLAIM)
    if (
        tenant is None
        or not tenant.intranet_uuid
        or not claim_uuid
        or str(claim_uuid).lower() != str(tenant.intranet_uuid).lower()
    ):
        logger.warning("Step-up for %s used someone else's passkey (%s)",
                       _real_username(request), claims.get("preferred_username"))
        messages.error(request, gettext("Der Passkey gehört nicht zu deinem Konto."))
        return back
    request.session[SESSION_KEY] = claims["auth_time"]
    return back
