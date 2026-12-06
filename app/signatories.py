"""Who may sign documents on behalf of the GmbH (CArtei#164): Geschäftsführung
members and Zeichnungsberechtigte — tenants, each for a term.
Checked here against the signing date, not in the DB: terms get corrected
retroactively, and a strict DB rule would block fixing them."""

from django.db.models import Q

from app.models import GmbhGeschaeftsfuehrungMember, Tenant, GmbhZeichnungsberechtigung


def _in_term(model, day):
    return model.objects.filter(starts_on__lte=day).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=day))


def may_sign(tenant, day) -> bool:
    """Was `tenant` allowed to sign for the GmbH on `day`?"""
    return (
        _in_term(GmbhGeschaeftsfuehrungMember, day).filter(tenant=tenant).exists()
        or _in_term(GmbhZeichnungsberechtigung, day).filter(tenant=tenant).exists()
    )


def signer_choices() -> list[Tenant]:
    """Everyone who ever had a GmbH signing term, for the signer dropdowns (the
    date is checked on upload, so past signers stay pickable for old documents).
    Each carries `signing_terms` ("start..end" ISO, space-separated, open end
    empty) so the form can grey out who couldn't sign on the entered date (#227)."""
    terms: dict[int, list] = {}
    for model in (GmbhGeschaeftsfuehrungMember, GmbhZeichnungsberechtigung):
        for tid, start, end in model.objects.values_list("tenant_id", "starts_on", "ends_on"):
            terms.setdefault(tid, []).append((start, end))
    people = list(Tenant.objects.filter(pk__in=terms).order_by("last_name", "first_name"))
    for t in people:
        t.signing_terms = " ".join(
            f"{s.isoformat()}..{e.isoformat() if e else ''}" for s, e in sorted(terms[t.pk])
        )
    return people
