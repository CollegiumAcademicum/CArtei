"""Test settings: no LDAP/Keycloak, SQLite in-memory, domain models temporarily managed."""
from pathlib import Path

from django.utils.csp import CSP

from app.features import parse_features

AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
SECRET_KEY = "test-secret-key-not-for-production"
DEBUG = True
CARTEI_ENV = "production"
CARTEI_FEATURES = parse_features("all")
ALLOWED_HOSTS = ["*"]
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "app",
]
MIDDLEWARE = [
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "mozilla_django_oidc.middleware.SessionRefresh",
    "app.middleware.FeatureMiddleware",
    "app.middleware.ImpersonationMiddleware",
    "app.middleware.TenantLocaleMiddleware",
    "app.middleware.RequiredProfileSetupMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]
ROOT_URLCONF = "cartei.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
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
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
# Mirrors settings i18n (TenantLocaleMiddleware).
LANGUAGE_CODE = "de-de"
FORMAT_MODULE_PATH = ["cartei.formats"]
LANGUAGES = [("de", "Deutsch"), ("en", "English")]
LOCALE_PATHS = [Path(__file__).resolve().parent.parent / "locale"]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGIN_REDIRECT_URL_FAILURE = "/info/?login=failed"
LOGOUT_REDIRECT_URL = "/"
_oidc = "https://kc.test/realms/test/protocol/openid-connect"
OIDC_OP_AUTHORIZATION_ENDPOINT = f"{_oidc}/auth"
OIDC_OP_TOKEN_ENDPOINT = f"{_oidc}/token"
OIDC_OP_USER_ENDPOINT = f"{_oidc}/userinfo"
OIDC_OP_JWKS_ENDPOINT = f"{_oidc}/certs"
OIDC_OP_LOGOUT_ENDPOINT = f"{_oidc}/logout"
OIDC_OP_LOGOUT_URL_METHOD = "app.auth.keycloak_logout_url"
OIDC_RP_CLIENT_ID = "cartei"
OIDC_RP_CLIENT_SECRET = "test"
OIDC_RP_SIGN_ALGO = "RS256"
OIDC_STORE_ID_TOKEN = True
OIDC_STEPUP_CLIENT_ID = "cartei-stepup"
OIDC_STEPUP_CLIENT_SECRET = "test-stepup"
STEPUP_MAX_AGE_SECONDS = 5 * 60
OIDC_EXEMPT_URLS = ["stepup_start", "stepup_callback"]
KEYCLOAK_REALM_URL = "https://kc.test/realms/test"
ACCOUNT_SELF_SERVICE_URL = f"{KEYCLOAK_REALM_URL}/account/"
CARTEI_STEPUP_DEV_BYPASS = False
# SessionRefresh (MIDDLEWARE): after this long, the next page load silently
# re-checks with Keycloak, re-syncing groups/clearance; refused -> logged out.
OIDC_RENEW_ID_TOKEN_EXPIRY_SECONDS = 15 * 60
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_HISTORY_DAYS = 30
# Mirrors settings.SECURE_CSP (form-action points at the test Keycloak).
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE],
    "style-src": [CSP.SELF],
    "font-src": [CSP.SELF],
    "img-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "form-action": [CSP.SELF, "https://kc.test"],
}
STATIC_URL = "static/"
STATIC_ROOT = "/tmp/cartei-test-static"
CARTEI_ADMIN_GROUP = "cn=admins,dc=test"
CARTEI_CLUSTER_GROUP = "cn=cluster,dc=test"
CARTEI_IMPERSONATION_GROUP = "cn=cartei_impersonation,dc=test"
CARTEI_GRANT_CLEARANCE_GROUP = "cn=cartei_grant_confidentiality_clearance,dc=test"
CARTEI_FINANZIERUNG_GROUP = "cn=cartei_finanzierung,dc=test"
CARTEI_OEFFENTLICHKEIT_GROUP = "cn=cartei_oeffentlichkeit,dc=test"
CARTEI_GMBH_GROUP = "cn=gr.gmbh,dc=test"
CARTEI_HELFER_MIETVERWALTUNG_GROUP = "cn=cartei_helfer_mietverwaltung,dc=test"
CARTEI_WERKSTATT_GROUP = "cn=cartei_werkstatt,dc=test"
LDAP_GROUPS_BASE = "cn=groups,dc=test"
LDAP_REQUIRE_GROUP = "cn=clearance,dc=test"
LDAP_USER_SEARCH_BASE = "cn=users,dc=test"
TENANT_ROLE_GROUPS = {
    "admin": ["admins"],
    "cluster": ["gr.cluster"],
    "belegium": ["gr.belegium"],
    "mietverwaltung": ["ag.mietverwaltung"],
    "mietverwaltung_helfer": ["cartei_helfer_mietverwaltung"],
    "werkstatt": ["cartei_werkstatt"],
    "finanzierung": ["cartei_finanzierung"],
    "granter": ["cartei_grant_clearance"],
    "oeffentlichkeit": ["cartei_oeffentlichkeit"],
}

BRIEFKASTENLISTE_IGNORE_ROOMS = False
CARTEI_VERSION = "dev"
# Tests create many users with passwords; the production hasher (PBKDF2) is slow
# on purpose. MD5 is fine for throwaway test users and cuts the suite time a lot.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
