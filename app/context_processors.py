from django.conf import settings

from app.features import FEATURES, feature_on
from app.deposit import can_edit_tariffs
from app.middleware import can_impersonate
from app.models import Tenant
from app.tenant_access import global_roles


def privileged(request):
    if not request.user.is_authenticated:
        return {}
    return {
        "current_tenant": Tenant.objects.filter(intranet_username=request.user.username).first(),
        "can_impersonate": can_impersonate(request.user),
        "can_edit_deposit_tariffs": can_edit_tariffs(global_roles(request.user)),
    }


def features(request):
    """{% if features.tenants %}: which parts are switched on (app/features.py)."""
    return {"features": {name: feature_on(name) for name in FEATURES}}


def version(request):
    return {"cartei_version": settings.CARTEI_VERSION, "is_staging": settings.CARTEI_ENV == "staging"}
