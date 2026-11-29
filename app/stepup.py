"""Passkey step-up ("sudo mode") for sensitive actions, done by Keycloak (CArtei#100).

A step-up is a Keycloak login asking for the passkey level
(acr_values=OIDC_STEPUP_ACR). No max_age=0: that would force the whole login
(password, OTP) again; Keycloak's LoA flow keeps the level-1 login and asks only
for the passkey, whose level has max age 0 there, so it is asked every time.
The backend records the verified id_token's auth_time only when its acr is that
level, so the routine silent re-check (prompt=none, no passkey) can never count. Actions then require that
recorded passkey login to be at most STEPUP_MAX_AGE_SECONDS old."""

import time

from django.conf import settings
from mozilla_django_oidc.views import OIDCAuthenticationRequestView

SESSION_KEY = "stepup_auth_time"


def record(request, id_token_claims) -> None:
    """Called with the verified id_token claims of every OIDC login."""
    if (
        settings.OIDC_STEPUP_ACR
        and id_token_claims.get("acr") == settings.OIDC_STEPUP_ACR
        and isinstance(id_token_claims.get("auth_time"), int)
    ):
        request.session[SESSION_KEY] = id_token_claims["auth_time"]


def is_fresh(request) -> bool:
    if settings.DEBUG and settings.CARTEI_STEPUP_DEV_BYPASS:
        return True
    auth_time = request.session.get(SESSION_KEY)
    return isinstance(auth_time, int) and 0 <= time.time() - auth_time <= settings.STEPUP_MAX_AGE_SECONDS


class StepUpRequestView(OIDCAuthenticationRequestView):
    """Like /login/, but asks Keycloak for the passkey level."""

    def get_extra_params(self, request):
        return {**super().get_extra_params(request), "acr_values": settings.OIDC_STEPUP_ACR}
