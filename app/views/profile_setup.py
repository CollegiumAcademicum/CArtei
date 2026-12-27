"""Required first-use profile confirmation for room holders."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from app import email_rights
from app.forms import ProfileSetupForm
from app.models import Tenant


@login_required
@require_http_methods(["GET", "POST"])
def profile_setup(request):
    tenant = request.profile_setup_tenant
    if tenant is None or not request.profile_setup_required:
        return redirect("dashboard")

    # The email is read-only here (#230): re-read it from FreeIPA so a fix made on
    # the account page shows up (and unblocks setup) as soon as the tenant returns.
    email_rights.account_state(tenant)

    if request.method == "POST":
        if getattr(request, "impersonator", None):
            raise PermissionDenied
        form = ProfileSetupForm(request.POST, tenant=tenant)
        if form.is_valid():
            with transaction.atomic():
                tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
                tenant.phone = form.cleaned_data["phone"] or None
                tenant.mailbox_list_opt_in = form.cleaned_data["mailbox_list_opt_in"] == "yes"
                tenant.is_flinta = form.cleaned_data["is_flinta"] == "yes"
                tenant.profile_setup_completed_at = timezone.now()
                tenant.save(update_fields=[
                    "phone", "mailbox_list_opt_in",
                    "is_flinta", "profile_setup_completed_at",
                ])
            destination = request.POST.get("next", "")
            if destination.startswith("/") and url_has_allowed_host_and_scheme(
                destination, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
            ):
                return redirect(destination)
            return redirect("dashboard")
        next_path = request.POST.get("next", "")
    else:
        form = ProfileSetupForm(tenant=tenant, initial={"phone": tenant.phone})
        next_path = request.GET.get("next", "")

    return render(request, "app/profile_setup.html", {
        "form": form,
        "next_path": next_path,
        "email": tenant.email,
        "account_url": settings.ACCOUNT_SELF_SERVICE_URL,
    })
