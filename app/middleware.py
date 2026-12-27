from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import translation
from django.utils.cache import patch_vary_headers

from app.features import CORE_URLS, URL_FEATURES, feature_on
from app.models import Tenant
from app.profile_setup import profile_setup_required, resident_for_user


IMPERSONATED_USER_SESSION_KEY = "cartei_impersonated_user_id"
# Django group (synced from CARTEI_IMPERSONATION_GROUP) whose members may
# impersonate other users. A plain group, not is_superuser, so it grants
# exactly this one capability and nothing implicit.
IMPERSONATION_GROUP = "cartei_impersonation"


def can_impersonate(user) -> bool:
    return (
        user.is_authenticated
        and user.is_active
        and user.groups.filter(name=IMPERSONATION_GROUP).exists()
    )


def impersonation_excluded_groups() -> set[str]:
    """Groups whose members may never be impersonated: other impersonators,
    admins, and clearance granters (prevents vertical privilege escalation)."""
    return {
        IMPERSONATION_GROUP,
        *settings.TENANT_ROLE_GROUPS.get("admin", ()),
        *settings.TENANT_ROLE_GROUPS.get("granter", ()),
    }


def _set_audit_actor(conn, username: str, source: str = "HUMAN") -> None:
    # Trigger-based audit reads these Postgres settings; SQLite (tests) has no set_config.
    if conn.vendor != "postgresql":
        return
    with conn.cursor() as c:
        c.execute("SELECT set_config('cartei.changed_by', %s, true)", [username])
        c.execute("SELECT set_config('cartei.change_source', %s, true)", [source])


class FeatureMiddleware:
    """404 for every part of CArtei that isn't switched on here (app/features.py)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        name = request.resolver_match.url_name
        if name is None or name in CORE_URLS:
            return None
        if name not in URL_FEATURES or not feature_on(URL_FEATURES[name]):
            raise Http404(f"{name} is not switched on")
        return None


class ImpersonationMiddleware:
    """Use the selected account for authorization while retaining the real login."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.impersonator = None
        real_user = request.user
        target_id = request.session.get(IMPERSONATED_USER_SESSION_KEY)
        if target_id is not None:
            if not can_impersonate(real_user):
                request.session.pop(IMPERSONATED_USER_SESSION_KEY, None)
            else:
                target = get_user_model().objects.filter(
                    pk=target_id, is_active=True,
                ).exclude(groups__name__in=impersonation_excluded_groups()).first()
                if target is None:
                    request.session.pop(IMPERSONATED_USER_SESSION_KEY, None)
                else:
                    request.impersonator = real_user
                    request.user = target
        return self.get_response(request)


class RequiredProfileSetupMiddleware:
    """Block app actions until a current or future resident confirms their data."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.profile_setup_tenant = None
        request.profile_setup_required = False
        tenant = resident_for_user(request.user) if feature_on("profile_setup") else None
        if tenant is not None:
            request.profile_setup_tenant = tenant
            request.profile_setup_required = profile_setup_required(tenant)
        if request.profile_setup_required:
            allowed = {
                reverse("profile_setup"), reverse("login"), reverse("logout"),
                reverse("landing"), reverse("impersonation_stop"),
            }
            path = request.path_info
            static_prefix = "/" + settings.STATIC_URL.lstrip("/")
            if path not in allowed and not path.startswith(static_prefix):
                destination = reverse("profile_setup")
                return redirect(f"{destination}?{urlencode({'next': request.get_full_path()})}")
        return self.get_response(request)


class AuditActorMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(request.user, "is_authenticated", False):
            return self.get_response(request)
        with transaction.atomic():
            impersonator = getattr(request, "impersonator", None)
            actor = (
                f"{impersonator.username} (als {request.user.username})"
                if impersonator else request.user.username
            )
            _set_audit_actor(connection, actor)
            return self.get_response(request)


def tenant_language(user) -> str | None:
    """The viewer's supported tenant.locale ("en-GB" -> "en"), or None."""
    if not user.is_authenticated:
        return None
    locale = Tenant.objects.filter(intranet_username=user.username).values_list("locale", flat=True).first()
    lang = (locale or "").split("-")[0].lower()
    return lang if lang in dict(settings.LANGUAGES) else None


class TenantLocaleMiddleware:
    """UI language: viewer's tenant.locale, else Accept-Language, else German.
    After ImpersonationMiddleware, so admins see the impersonated user's language."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        lang = tenant_language(request.user) or translation.get_language_from_request(request)
        translation.activate(lang)
        request.LANGUAGE_CODE = translation.get_language()
        response = self.get_response(request)
        patch_vary_headers(response, ("Accept-Language",))
        response.headers.setdefault("Content-Language", request.LANGUAGE_CODE)
        return response
