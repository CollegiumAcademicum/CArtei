"""Who may sign documents on behalf of the GmbH (CArtei#164): Geschäftsführung
members linked to their tenant, and Zeichnungsberechtigungen — each for a term.
Checked here against the signing date, not in the DB: terms get corrected
retroactively, and a strict DB rule would block fixing them."""

from django.db.models import Q

from app.models import GeschaeftsfuehrungMember, Tenant, Zeichnungsberechtigung


def _in_term(model, day):
    return model.objects.filter(starts_on__lte=day).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=day))


def may_sign(tenant, day) -> bool:
    """Was `tenant` allowed to sign for the GmbH on `day`?"""
    return (
        _in_term(GeschaeftsfuehrungMember, day).filter(tenant=tenant).exists()
        or _in_term(Zeichnungsberechtigung, day).filter(tenant=tenant).exists()
    )


def signer_choices() -> list[Tenant]:
    """Everyone who ever had a GmbH signing term, for the signer dropdowns (the
    date is checked on upload, so past signers stay pickable for old documents)."""
    ids = set(
        GeschaeftsfuehrungMember.objects.filter(tenant__isnull=False).values_list("tenant_id", flat=True)
    ) | set(Zeichnungsberechtigung.objects.values_list("tenant_id", flat=True))
    return list(Tenant.objects.filter(pk__in=ids).order_by("last_name", "first_name"))
