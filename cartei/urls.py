import logging

from django.conf import settings
from django.http import HttpResponse
from django.contrib.auth import views as auth_views
from django.shortcuts import redirect
from django.templatetags.static import static
from django.urls import include, path
from django.views.defaults import permission_denied
from django.views.generic import RedirectView
from mozilla_django_oidc import views as oidc_views

from app.auth import KeycloakCallbackView
from app import stepup


def _root(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return redirect("landing")


def _version(request):
    """Public: which commit is running (deploy checks)."""
    return HttpResponse(settings.CARTEI_VERSION, content_type="text/plain")


def _forbidden(request, exception=None):
    """Every 403 leaves a line (CArtei#249); the page is Django's default."""
    impersonator = getattr(request, "impersonator", None)
    user = impersonator or request.user
    logging.getLogger("app.security").warning(
        "event=permission_denied user=%s%s method=%s path=%s",
        user.username if user.is_authenticated else "-",
        f" as={request.user.username}" if impersonator else "",
        request.method, request.path,
    )
    return permission_denied(request, exception)


handler403 = _forbidden

urlpatterns = [
    path("", _root),
    path("version/", _version, name="version"),
    path("version", _version),  # monitoring probes (Beszel) call it without the slash
    # Browsers probe /favicon.ico regardless of <link rel="icon"> (bookmarks, non-HTML responses).
    path("favicon.ico", RedirectView.as_view(url=static("app/favicon-32.png"), permanent=True)),
    path("login/", oidc_views.OIDCAuthenticationRequestView.as_view(), name="login"),
    path("stepup/", stepup.start, name="stepup_start"),
    path("stepup/callback/", stepup.callback, name="stepup_callback"),
    path("oidc/callback/", KeycloakCallbackView.as_view(), name="oidc_authentication_callback"),
    path("logout/", oidc_views.OIDCLogoutView.as_view(), name="logout"),
    # Same views under the library's names: SessionRefresh reverses these to exempt them.
    path("login/", oidc_views.OIDCAuthenticationRequestView.as_view(), name="oidc_authentication_init"),
    path("logout/", oidc_views.OIDCLogoutView.as_view(), name="oidc_logout"),
    path("", include("app.urls")),
]

# Local development only: password login for seed_dev_data's demo accounts.
if settings.DEBUG:
    urlpatterns.insert(0, path(
        "dev-login/", auth_views.LoginView.as_view(template_name="app/dev_login.html"), name="dev_login",
    ))
