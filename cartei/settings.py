import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP
from dotenv import load_dotenv

from app.features import parse_features

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)

_INSECURE_KEYS = frozenset({
    "insecure-dev-key-do-not-use-in-production",
    "CHANGE_ME",
    "",
})
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "insecure-dev-key-do-not-use-in-production")
DEBUG = os.environ.get("DEBUG", "false").lower() == "true"

if not DEBUG and (SECRET_KEY in _INSECURE_KEYS or len(SECRET_KEY) < 32):
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be set to a random value of at least 32 characters in production."
    )

# "staging" is the test instance: made-up data, no mail, no FreeIPA writes (below).
CARTEI_ENV = os.environ.get("CARTEI_ENV") or "production"
if CARTEI_ENV not in ("production", "staging"):
    raise ImproperlyConfigured(f"CARTEI_ENV must be production or staging, not {CARTEI_ENV!r}.")

# The launched parts, comma-separated, or "all" (app/features.py). Empty = none.
CARTEI_FEATURES = parse_features(os.environ.get("CARTEI_FEATURES", ""))

ALLOWED_HOSTS = os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "app",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "mozilla_django_oidc.middleware.SessionRefresh",
    "app.middleware.FeatureMiddleware",
    "app.middleware.ImpersonationMiddleware",
    "app.middleware.TenantLocaleMiddleware",
    "app.middleware.RequiredProfileSetupMiddleware",
    "app.middleware.AuditActorMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "cartei.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.template.context_processors.csp",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "app.context_processors.privileged",
                "app.context_processors.version",
                "app.context_processors.features",
            ],
        },
    }
]

WSGI_APPLICATION = "cartei.wsgi.application"

_db_url = urlparse(os.environ.get("DATABASE_URL", "postgresql://localhost/cartei"))
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _db_url.path.lstrip("/"),
        "USER": _db_url.username or "",
        "PASSWORD": _db_url.password or "",
        "HOST": _db_url.hostname or "localhost",
        "PORT": str(_db_url.port or 5432),
    }
}

LANGUAGE_CODE = "de-de"
FORMAT_MODULE_PATH = ["cartei.formats"]  # ISO 8601 dates everywhere (#210)
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
# UI language per request: tenant.locale -> browser -> German (TenantLocaleMiddleware).
LANGUAGES = [("de", "Deutsch"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGIN_REDIRECT_URL_FAILURE = "/info/?login=failed"
LOGOUT_REDIRECT_URL = "/"

# Login: Keycloak (OIDC), which federates the FreeIPA directory. Endpoints are
# the realm's standard Keycloak paths (see /.well-known/openid-configuration).
KEYCLOAK_REALM_URL = os.environ.get(
    "KEYCLOAK_REALM_URL", "https://id.ca-hd.de/realms/collegium"
).rstrip("/")
# Where tenants change their own email (#230): the Keycloak account page; the LDAP
# federation is WRITABLE, so the change lands in FreeIPA.
ACCOUNT_SELF_SERVICE_URL = os.environ.get("ACCOUNT_SELF_SERVICE_URL", f"{KEYCLOAK_REALM_URL}/account/")
_oidc = f"{KEYCLOAK_REALM_URL}/protocol/openid-connect"
OIDC_OP_AUTHORIZATION_ENDPOINT = f"{_oidc}/auth"
OIDC_OP_TOKEN_ENDPOINT = f"{_oidc}/token"
OIDC_OP_USER_ENDPOINT = f"{_oidc}/userinfo"
OIDC_OP_JWKS_ENDPOINT = f"{_oidc}/certs"
OIDC_OP_LOGOUT_ENDPOINT = f"{_oidc}/logout"
OIDC_OP_LOGOUT_URL_METHOD = "app.auth.keycloak_logout_url"
OIDC_RP_CLIENT_ID = os.environ.get("OIDC_RP_CLIENT_ID", "cartei")
OIDC_RP_CLIENT_SECRET = os.environ.get("OIDC_RP_CLIENT_SECRET", "")
OIDC_RP_SIGN_ALGO = "RS256"
OIDC_RP_SCOPES = "openid email profile"
OIDC_USE_PKCE = True
OIDC_STORE_ID_TOKEN = True  # id_token_hint for Keycloak logout
# SessionRefresh (MIDDLEWARE): after this long, the next page load silently
# re-checks with Keycloak, re-syncing groups/clearance; refused -> logged out.
OIDC_RENEW_ID_TOKEN_EXPIRY_SECONDS = 15 * 60

# Passkey step-up for sensitive actions (app/stepup.py, CArtei#100): a dedicated
# confidential Keycloak client whose browser flow is passkey-only, and how long
# one passkey confirmation stays valid.
OIDC_STEPUP_CLIENT_ID = os.environ.get("OIDC_STEPUP_CLIENT_ID", "cartei-stepup")
OIDC_STEPUP_CLIENT_SECRET = os.environ.get("OIDC_STEPUP_CLIENT_SECRET", "")
STEPUP_MAX_AGE_SECONDS = 5 * 60
# The step-up round trip must not be detoured by SessionRefresh's silent re-check
# (it would drop the callback's code).
OIDC_EXEMPT_URLS = ["stepup_start", "stepup_callback"]
# DEBUG only (/dev-login/ has no Keycloak): treat every session as stepped up.
CARTEI_STEPUP_DEV_BYPASS = os.environ.get("CARTEI_STEPUP_DEV_BYPASS", "false").lower() == "true"

AUTHENTICATION_BACKENDS = ["app.auth.KeycloakOIDCBackend"]
if DEBUG:  # /dev-login/ for seed_dev_data's password accounts (cartei/urls.py)
    AUTHENTICATION_BACKENDS.append("django.contrib.auth.backends.ModelBackend")

# LDAP — read-only lookups (clearance/AG members) by the service bind; login no
# longer touches it. Skipped gracefully if python-ldap is not installed.
LDAP_SERVER_URI = os.environ.get("LDAP_SERVER_URI", "ldap://localhost")
LDAP_BIND_DN = os.environ.get("LDAP_BIND_DN", "")
LDAP_BIND_PASSWORD = os.environ.get("LDAP_BIND_PASSWORD", "")
LDAP_GLOBAL_OPTIONS = {}
try:
    import ldap

    LDAP_GLOBAL_OPTIONS[ldap.OPT_REFERRALS] = 0
    LDAP_GLOBAL_OPTIONS[ldap.OPT_X_TLS_REQUIRE_CERT] = ldap.OPT_X_TLS_DEMAND
    _ca_cert = os.environ.get("LDAP_CA_CERT_PATH", "")
    if _ca_cert:
        try:
            ldap.set_option(ldap.OPT_X_TLS_CACERTFILE, _ca_cert)
            LDAP_GLOBAL_OPTIONS[ldap.OPT_X_TLS_CACERTFILE] = _ca_cert
            LDAP_GLOBAL_OPTIONS[ldap.OPT_X_TLS_REQUIRE_CERT] = ldap.OPT_X_TLS_DEMAND
        except ValueError as exc:
            # macOS Secure Transport in local dev does not support OPT_X_TLS_CACERTFILE.
            # Never silently disable certificate verification outside macOS DEBUG.
            if sys.platform == "darwin" and DEBUG:
                LDAP_GLOBAL_OPTIONS[ldap.OPT_X_TLS_REQUIRE_CERT] = ldap.OPT_X_TLS_NEVER
                LDAP_GLOBAL_OPTIONS[ldap.OPT_X_TLS_NEWCTX] = 0
            else:
                raise ImproperlyConfigured(
                    f"Failed to configure LDAP_CA_CERT_PATH={_ca_cert!r}: {exc}"
                ) from exc
except ImportError:
    pass

CARTEI_ADMIN_GROUP = os.environ.get(
    "CARTEI_ADMIN_GROUP",
    "cn=cartei_admin,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de",
)
CARTEI_CLUSTER_GROUP = os.environ.get(
    "CARTEI_CLUSTER_GROUP",
    "cn=gr.cluster,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de",
)
# Read+write tenant access. Like the admin/cluster groups it is not an AG-prefixed
# cn, so _sync_groups maps this DN to the "cartei_mietverwaltung" marker.
CARTEI_MIETVERWALTUNG_GROUP = os.environ.get(
    "CARTEI_MIETVERWALTUNG_GROUP",
    "cn=cartei_mietverwaltung,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de",
)
CARTEI_HELFER_MIETVERWALTUNG_GROUP = os.environ.get(
    "CARTEI_HELFER_MIETVERWALTUNG_GROUP",
    "cn=cartei_helfer_mietverwaltung,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de",
)
# LDAP group whose members may impersonate other users. _sync_groups maps this
# DN to the "cartei_impersonation" Django group (granted/revoked by membership
# on every login, like the other rights groups). A plain group — NOT is_superuser
# — so it grants only impersonation and nothing implicit. A missing or blank env
# value falls back to this standard DN.
CARTEI_IMPERSONATION_GROUP = os.environ.get("CARTEI_IMPERSONATION_GROUP") or (
    "cn=cartei_impersonation,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de"
)
# Members may grant confidentiality_clearance (#65); _sync_groups maps this DN to
# the "cartei_grant_clearance" Django group.
CARTEI_GRANT_CLEARANCE_GROUP = os.environ.get("CARTEI_GRANT_CLEARANCE_GROUP") or (
    "cn=cartei_grant_confidentiality_clearance,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de"
)
# Members may read SEPA-Lastschriftmandate (role "finanzierung"); _sync_groups maps
# this DN to the "cartei_finanzierung" Django group.
CARTEI_FINANZIERUNG_GROUP = os.environ.get("CARTEI_FINANZIERUNG_GROUP") or (
    "cn=cartei_finanzierung,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de"
)
# AG Öffentlichkeit: members may read Photoerlaubnisse (role "oeffentlichkeit");
# _sync_groups maps this DN to the "cartei_oeffentlichkeit" Django group. A
# dedicated group, never ag.oeffentlichkeit: AG groups are self-joinable.
CARTEI_OEFFENTLICHKEIT_GROUP = os.environ.get("CARTEI_OEFFENTLICHKEIT_GROUP") or (
    "cn=cartei_oeffentlichkeit,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de"
)
# AG Werkstatt: members may edit room furniture (Ausstattung) and see/fix damages
# (role "werkstatt"); _sync_groups maps this DN to the "cartei_werkstatt" Django
# group (CArtei#255). A dedicated group, never ag.werkstatt: AG groups are self-joinable.
CARTEI_WERKSTATT_GROUP = os.environ.get("CARTEI_WERKSTATT_GROUP") or (
    "cn=cartei_werkstatt,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de"
)
# Members may edit the GmbH Geschäftsführung (names on official documents);
# _sync_groups maps this DN to the "cartei_gmbh" Django group.
CARTEI_GMBH_GROUP = os.environ.get("CARTEI_GMBH_GROUP") or (
    "cn=gr.gmbh,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de"
)
LDAP_USER_SEARCH_BASE = os.environ.get(
    "LDAP_USER_SEARCH_BASE",
    "cn=users,cn=accounts,dc=intranet,dc=ca-hd,dc=de",
)
LDAP_GROUPS_BASE = os.environ.get(
    "LDAP_GROUPS_BASE",
    "cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de",
)
LDAP_REQUIRE_GROUP = os.environ.get(
    "LDAP_REQUIRE_GROUP",
    "cn=confidentiality_clearance,cn=groups,cn=accounts,dc=intranet,dc=ca-hd,dc=de",
)

# FreeIPA provisioning (CArtei creates the account; see app/ldap_utils). Needs a
# service account holding the "CArtei User Provisioner" role. Empty IPA_SERVER
# disables provisioning (dev / no-LDAP).
IPA_SERVER = os.environ.get("IPA_SERVER", "")
IPA_PROVISION_USER = os.environ.get("IPA_PROVISION_USER", "")
IPA_PROVISION_PASSWORD = os.environ.get("IPA_PROVISION_PASSWORD", "")
# "true"/"false", or a path to a CA bundle. FreeIPA serves HTTPS with its own CA
# (the same one that signs LDAPS), so if unset, trust the LDAP CA cert — else the
# API call fails with "self-signed certificate in certificate chain".
_ipa_verify = os.environ.get("IPA_VERIFY_SSL", "").strip()
if not _ipa_verify:
    IPA_VERIFY_SSL = os.environ.get("LDAP_CA_CERT_PATH", "") or True
elif _ipa_verify.lower() in ("true", "false"):
    IPA_VERIFY_SSL = _ipa_verify.lower() == "true"
else:
    IPA_VERIFY_SSL = _ipa_verify  # path to a CA bundle

# Email (SMTP) — tenant onboarding + automated notifications. Sends via the org
# mail relay (the same one Zammad uses); from a noreply address.
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "true").lower() != "false"
# Never let a dead/filtered relay hang a request — fail fast, then the caller
# links the account anyway and shows an "E-Mail fehlgeschlagen" warning.
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10"))
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@ca-hd.de")
if CARTEI_ENV == "staging":
    # Whatever .env says. "dummy", not "console": welcome mails contain passwords
    # and stdout ends up in the log store.
    EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
    IPA_SERVER = IPA_PROVISION_USER = IPA_PROVISION_PASSWORD = ""
# Onboarding email links. INTRANET_URL: where the tenant logs in. GUIDE: the
# how-to for changing the one-time password + setting up WLAN.
INTRANET_URL = os.environ.get("INTRANET_URL", "https://intranet.ca-hd.de/home")
PASSWORD_GUIDE_URL = os.environ.get("PASSWORD_GUIDE_URL", "https://collegiumacademicum.de/internet/")

# Maps a section role to the LDAP-synced Django group name(s) that grant it.
# These are the Django group names produced by app/auth.KeycloakOIDCBackend:
# the cluster LDAP group is synced as "gr.cluster"; AG groups keep their raw cn.
# Override per role via env with a comma-separated list, e.g.
#   TENANT_GROUP_MIETVERWALTUNG=ag.mietverwaltung,ag.hausverwaltung
def _group_list(env_key: str, default: str) -> list[str]:
    return [g.strip() for g in os.environ.get(env_key, default).split(",") if g.strip()]


TENANT_ROLE_GROUPS = {
    # "admins" is the synced marker name that CARTEI_ADMIN_GROUP maps to (see
    # app/auth.KeycloakOIDCBackend); the "admin" role can view/edit all fields.
    "admin": _group_list("TENANT_GROUP_ADMIN", "admins"),
    "cluster": _group_list("TENANT_GROUP_CLUSTER", "gr.cluster"),
    "belegium": _group_list("TENANT_GROUP_BELEGIUM", "gr.belegium"),
    "mietverwaltung": _group_list("TENANT_GROUP_MIETVERWALTUNG", "cartei_mietverwaltung"),
    "mietverwaltung_helfer": _group_list("TENANT_GROUP_MIETVERWALTUNG_HELFER", "cartei_helfer_mietverwaltung"),
    # AG Werkstatt: may edit room furniture (Ausstattung) only, nothing else.
    "werkstatt": _group_list("TENANT_GROUP_WERKSTATT", "cartei_werkstatt"),
    "finanzierung": _group_list("TENANT_GROUP_FINANZIERUNG", "cartei_finanzierung"),
    "granter": _group_list("TENANT_GROUP_GRANTER", "cartei_grant_clearance"),
    # AG Öffentlichkeit: may view/download Photoerlaubnis status and PDFs only.
    "oeffentlichkeit": _group_list("TENANT_GROUP_OEFFENTLICHKEIT", "cartei_oeffentlichkeit"),
}

USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "false").lower() == "true"
_https = os.environ.get("HTTPS_ENABLED", "false").lower() == "true"
SESSION_COOKIE_SECURE = _https
# Shared devices: the cookie dies with the browser, and the server-side session
# expires after SESSION_COOKIE_AGE regardless (browsers that restore tabs also
# restore session cookies). Re-login is usually a silent Keycloak SSO redirect.
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_AGE = int(os.environ.get("SESSION_COOKIE_AGE", str(12 * 60 * 60)))
# Ended sessions stay in the admin login history this long (purge_sessions).
SESSION_HISTORY_DAYS = int(os.environ.get("SESSION_HISTORY_DAYS", "30"))
CSRF_COOKIE_SECURE = _https
_csrf_origins = os.environ.get("CSRF_TRUSTED_ORIGINS", "")
CSRF_TRUSTED_ORIGINS = [o.strip() for o in _csrf_origins.split(",") if o.strip()]
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0"))
# Opt-in: subdomains/preload pin every *.ca-hd.de host to HTTPS and are hard to undo.
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.environ.get("SECURE_HSTS_INCLUDE_SUBDOMAINS", "false").lower() == "true"
SECURE_HSTS_PRELOAD = os.environ.get("SECURE_HSTS_PRELOAD", "false").lower() == "true"
SECURE_REFERRER_POLICY = "same-origin"

# CSP: inline <script> needs nonce="{{ csp_nonce }}"; no inline on*= handlers.
# No inline style= either: styles live in ca.css (CArtei#252). form-action needs
# Keycloak: the logout POST redirects there. CSP_REPORT_ONLY=true is the escape
# hatch: violations are only logged in the browser console, nothing is blocked.
_keycloak = urlparse(KEYCLOAK_REALM_URL)
_csp = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE],
    "style-src": [CSP.SELF],
    "font-src": [CSP.SELF],
    "img-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "form-action": [CSP.SELF, f"{_keycloak.scheme}://{_keycloak.netloc}"],
}
if os.environ.get("CSP_REPORT_ONLY", "false").lower() == "true":
    SECURE_CSP_REPORT_ONLY = _csp
else:
    SECURE_CSP = _csp

from cartei.logging_config import LOGGING  # noqa: E402

# Rollout stopgap: list opted-in tenants that have no room assignment yet (empty WG column).
BRIEFKASTENLISTE_IGNORE_ROOMS = os.environ.get("BRIEFKASTENLISTE_IGNORE_ROOMS", "false").lower() == "true"

# Git commit the image was built from (Dockerfile build-arg); shown in the footer and at /version/.
CARTEI_VERSION = os.environ.get("CARTEI_VERSION", "dev")
