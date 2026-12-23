from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.utils import translation

from app.deposit import KEY_MAILBOX, KEY_ROOM, calculate_deposit
from app.models import (
    Building,
    DamageCost,
    DamageSize,
    DepositSettlement,
    GmbhGeschaeftsfuehrungMember,
    Room,
    RoomDamage,
    RoomDamageLine,
    Tenant,
    TenantRoomAssignment,
    Uebergabe,
    WG,
)

@pytest.fixture(autouse=True)
def _restore_language():
    # TenantLocaleMiddleware activates the request language on the thread and
    # never resets it; don't leak an Accept-Language: en request into later tests.
    with translation.override(translation.get_language()):
        yield


ROLE_GROUPS = {
    "mietverwaltung": ["ag.mietverwaltung"],
    "finanzierung": ["ag.finanzierung"],
    "admin": ["admins"],
}


def _login(client, username, groups=()):
    user = User.objects.create_user(username=username, password="pw")
    for g in groups:
        grp, _ = Group.objects.get_or_create(name=g)
        user.groups.add(grp)
    client.force_login(user)
    return user


def _room():
    b = Building.objects.create(name="Neubau")
    wg = WG.objects.create(building=b, name="1.01", cluster="1A")
    return Room.objects.create(wg=wg, name="1.01.1", size_sqm="14.00")


def _geschaeftsfuehrung():
    gf = Tenant.objects.create(first_name="Erika", last_name="Geschäftsführerin", email="gf@ca.de")
    GmbhGeschaeftsfuehrungMember.objects.create(tenant=gf, starts_on=date(2024, 1, 1))


def _seed_costs():
    defaults = {DamageSize.LT1: Decimal("10.00"), DamageSize.MID: Decimal("25.00"), DamageSize.GT: Decimal("50.00")}
    for line_val in RoomDamageLine.values:
        if line_val == RoomDamageLine.SONSTIGES:
            DamageCost.objects.create(line=line_val, size=None, base_cost=Decimal("0.00"))
        else:
            for size_val, cost in defaults.items():
                DamageCost.objects.create(line=line_val, size=size_val, base_cost=cost)
    DamageCost.objects.create(line=KEY_ROOM, size=None, base_cost=Decimal("30.00"))
    DamageCost.objects.create(line=KEY_MAILBOX, size=None, base_cost=Decimal("15.00"))


@pytest.mark.django_db
def test_basic_deposit_calculation_keys_and_fixed_damages_still_charged():
    _seed_costs()
    room = _room()
    tenant = Tenant.objects.create(first_name="Ada", last_name="Muster", email="ada@ca.de")
    assignment = TenantRoomAssignment.objects.create(
        tenant=tenant,
        room=room,
        moved_in=date(2025, 1, 1),
        moved_out=date(2025, 12, 31),
        key_received=date(2025, 1, 1),
        key_returned=None,
        deposit_amount=Decimal("300.00"),
    )
    RoomDamage.objects.create(
        room=room,
        line=RoomDamageLine.WAND_FLECKEN,
        size=DamageSize.MID,
        created_at=datetime(2025, 6, 15, 12, 0, tzinfo=timezone.utc),
        created_by=tenant,
    )
    RoomDamage.objects.create(
        room=room,
        line=RoomDamageLine.BODEN_FLECKEN,
        size=DamageSize.GT,
        created_at=datetime(2025, 5, 1, 12, 0, tzinfo=timezone.utc),
        created_by=tenant,
        fixed_at=datetime(2025, 5, 10, 12, 0, tzinfo=timezone.utc),
    )

    breakdown = calculate_deposit(assignment)
    assert breakdown.deposit_amount == Decimal("300.00")
    assert breakdown.calculated_deduction == Decimal("105.00")
    assert breakdown.refund_amount == Decimal("195.00")
    assert len(breakdown.items) == 3
    assert any(item.is_fixed for item in breakdown.items)


@pytest.mark.django_db
def test_handover_day_damage_charged_only_to_outgoing_not_incoming():
    _seed_costs()
    room = _room()
    inspector = Tenant.objects.create(first_name="MV", last_name="Staff", email="mv@ca.de")
    outgoing = Tenant.objects.create(first_name="Out", last_name="Going", email="out@ca.de")
    incoming = Tenant.objects.create(first_name="In", last_name="Coming", email="in@ca.de")

    out_a = TenantRoomAssignment.objects.create(
        tenant=outgoing, room=room, moved_in=date(2025, 1, 1), moved_out=date(2025, 6, 30),
        deposit_amount=Decimal("400.00"),
    )
    in_a = TenantRoomAssignment.objects.create(
        tenant=incoming, room=room, moved_in=date(2025, 6, 30), moved_out=date(2025, 12, 31),
        deposit_amount=Decimal("400.00"),
    )
    Uebergabe.objects.create(
        room=room,
        outgoing_assignment=out_a,
        incoming_assignment=in_a,
        conducted_by=inspector,
        conducted_at=datetime(2025, 6, 30, 14, 0, tzinfo=timezone.utc),
        completed_at=datetime(2025, 6, 30, 14, 30, tzinfo=timezone.utc),
    )
    RoomDamage.objects.create(
        room=room, line=RoomDamageLine.WAND_LOECHER, size=DamageSize.MID,
        created_at=datetime(2025, 6, 30, 14, 15, tzinfo=timezone.utc),
        created_by=inspector,
    )

    out_bd = calculate_deposit(out_a)
    in_bd = calculate_deposit(in_a)
    assert out_bd.calculated_deduction == Decimal("25.00")
    assert len(out_bd.items) == 1
    assert in_bd.calculated_deduction == Decimal("0.00")
    assert len(in_bd.items) == 0


@pytest.mark.django_db
def test_sublet_damages_deducted_from_sublet_deposit_not_main_tenant():
    _seed_costs()
    room = _room()
    main_t = Tenant.objects.create(first_name="Main", last_name="Tenant", email="main@ca.de")
    sub_t = Tenant.objects.create(first_name="Sub", last_name="Tenant", email="sub@ca.de")

    main_a = TenantRoomAssignment.objects.create(
        tenant=main_t, room=room, moved_in=date(2025, 1, 1), moved_out=date(2025, 12, 31),
        deposit_amount=Decimal("400.00"),
    )
    sub_a = TenantRoomAssignment.objects.create(
        tenant=sub_t, room=room, moved_in=date(2025, 4, 1), moved_out=date(2025, 6, 30),
        is_sublet=True, sublet_of_tenant=main_t, deposit_amount=Decimal("200.00"),
    )

    RoomDamage.objects.create(
        room=room, line=RoomDamageLine.WAND_FLECKEN, size=DamageSize.LT1,
        created_at=datetime(2025, 2, 10, 10, 0, tzinfo=timezone.utc), created_by=main_t,
    )
    RoomDamage.objects.create(
        room=room, line=RoomDamageLine.MATRATZE_FLECKEN, size=DamageSize.GT,
        created_at=datetime(2025, 5, 15, 10, 0, tzinfo=timezone.utc), created_by=sub_t,
    )

    sub_bd = calculate_deposit(sub_a)
    assert sub_bd.calculated_deduction == Decimal("50.00")
    assert sub_bd.refund_amount == Decimal("150.00")
    assert len(sub_bd.items) == 1

    main_bd = calculate_deposit(main_a)
    assert main_bd.calculated_deduction == Decimal("10.00")
    assert main_bd.refund_amount == Decimal("390.00")
    assert len(main_bd.items) == 1


@pytest.mark.django_db
def test_missing_deposit_cannot_be_invented_or_settled(settings):
    _seed_costs()
    settings.TENANT_ROLE_GROUPS = ROLE_GROUPS
    room = _room()
    tenant = Tenant.objects.create(first_name="No", last_name="Deposit", email="nodep@ca.de")
    assignment = TenantRoomAssignment.objects.create(
        tenant=tenant, room=room, moved_in=date(2025, 1, 1), moved_out=date(2025, 9, 30),
        deposit_amount=None,
    )

    bd = calculate_deposit(assignment)
    assert bd.deposit_amount is None
    assert bd.refund_amount is None

    c = Client()
    _login(c, "mv_nodep", groups=["ag.mietverwaltung"])
    get_resp = c.get(f"/assignments/{assignment.pk}/kaution/")
    assert get_resp.status_code == 200
    assert "keine Kaution hinterlegt" in get_resp.content.decode()
    assert 'value="settle"' not in get_resp.content.decode()

    post_resp = c.post(f"/assignments/{assignment.pk}/kaution/", {
        "settlement_action": "settle",
        "deposit_amount": "",
    })
    assert post_resp.status_code == 400
    assert not DepositSettlement.objects.filter(assignment=assignment, settled_at__isnull=False).exists()


@pytest.mark.django_db
def test_finanzierung_can_view_but_cannot_edit_deposit_or_tariffs(settings):
    _seed_costs()
    settings.TENANT_ROLE_GROUPS = ROLE_GROUPS
    room = _room()
    tenant = Tenant.objects.create(first_name="Fin", last_name="View", email="fin@ca.de")
    assignment = TenantRoomAssignment.objects.create(
        tenant=tenant, room=room, moved_in=date(2025, 1, 1), deposit_amount=Decimal("400.00"),
    )

    c = Client()
    _login(c, "fin", groups=["ag.finanzierung"])
    assert c.get("/kaution/tarife/").status_code == 403
    get_resp = c.get(f"/assignments/{assignment.pk}/kaution/")
    assert get_resp.status_code == 200
    assert 'name="settlement_action"' not in get_resp.content.decode()
    _geschaeftsfuehrung()
    assert c.get(f"/assignments/{assignment.pk}/kaution/pdf/").status_code == 200
    assert c.post(f"/assignments/{assignment.pk}/kaution/", {
        "settlement_action": "settle",
        "deposit_amount": "400.00",
    }).status_code == 403


@pytest.mark.django_db
def test_tariffs_view_permissions_and_edit(settings):
    _seed_costs()
    settings.TENANT_ROLE_GROUPS = ROLE_GROUPS
    c = Client()

    _login(c, "resident")
    assert c.get("/kaution/tarife/").status_code == 403

    _login(c, "mv", groups=["ag.mietverwaltung"])
    resp = c.get("/kaution/tarife/")
    assert resp.status_code == 200

    cost = DamageCost.objects.get(line=RoomDamageLine.WAND_FLECKEN, size=DamageSize.GT)
    post_data = {f"cost_{d.pk}": str(d.base_cost) for d in DamageCost.objects.all()}
    post_data[f"cost_{cost.pk}"] = "75.50"

    resp = c.post("/kaution/tarife/", post_data)
    assert resp.status_code == 302
    cost.refresh_from_db()
    assert cost.base_cost == Decimal("75.50")


@pytest.mark.django_db
def test_settle_blocks_further_edits_renders_readonly_and_snapshots_tariffs(settings):
    _seed_costs()
    settings.TENANT_ROLE_GROUPS = ROLE_GROUPS
    room = _room()
    tenant = Tenant.objects.create(first_name="Clara", last_name="Test", email="clara@ca.de")
    assignment = TenantRoomAssignment.objects.create(
        tenant=tenant, room=room, moved_in=date(2025, 1, 1), moved_out=date(2025, 9, 30),
        deposit_iban="DE89370400440532013000", deposit_amount=Decimal("400.00"),
    )
    dmg = RoomDamage.objects.create(
        room=room, line=RoomDamageLine.WAND_FLECKEN, size=DamageSize.MID, note="Fleck",
        created_at=datetime(2025, 8, 1, 12, 0, tzinfo=timezone.utc), created_by=tenant,
    )

    c = Client()
    _login(c, "mv_settle", groups=["ag.mietverwaltung"])

    html = c.get(f"/assignments/{assignment.pk}/kaution/").content.decode()
    assert 'name="settlement_action" value="settle"' in html

    resp = c.post(f"/assignments/{assignment.pk}/kaution/", {
        "settlement_action": "settle",
        "deposit_amount": "400.00",
        f"item_override_damage:{dmg.pk}": "45.00",
        f"item_note_damage:{dmg.pk}": "Ersatz laut Rechnung",
        "override_deduction": "",
        "note": "Mit Bewohnerin abgestimmt",
    })
    assert resp.status_code == 302

    settlement = DepositSettlement.objects.get(assignment=assignment)
    assert settlement.calculated_deduction == Decimal("45.00")
    assert settlement.settled_at is not None

    settled_html = c.get(f"/assignments/{assignment.pk}/kaution/").content.decode()
    assert 'value="save"' not in settled_html
    assert 'value="settle"' not in settled_html
    assert 'value="reopen"' in settled_html

    refused = c.post(f"/assignments/{assignment.pk}/kaution/", {
        "settlement_action": "save",
        "deposit_amount": "999.00",
        "note": "Tampered",
    })
    assert refused.status_code == 400
    settlement.refresh_from_db()
    assert settlement.deposit_amount == Decimal("400.00")
    assert settlement.note == "Mit Bewohnerin abgestimmt"

    DamageCost.objects.filter(line=RoomDamageLine.WAND_FLECKEN, size=DamageSize.MID).update(
        base_cost=Decimal("99.00")
    )
    assert calculate_deposit(assignment).calculated_deduction == Decimal("45.00")

    _geschaeftsfuehrung()
    pdf_resp = c.get(f"/assignments/{assignment.pk}/kaution/pdf/")
    assert pdf_resp.status_code == 200
    assert pdf_resp["Content-Type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF-")

    reopen = c.post(f"/assignments/{assignment.pk}/kaution/", {
        "settlement_action": "reopen",
    })
    assert reopen.status_code == 302
    assert not calculate_deposit(assignment).is_settled


@pytest.mark.django_db
def test_pdf_on_letterhead_german_iso_and_needs_geschaeftsfuehrung(settings):
    from app.document_generation.deposit_pdf import build_data

    _seed_costs()
    settings.TENANT_ROLE_GROUPS = ROLE_GROUPS
    room = _room()
    tenant = Tenant.objects.create(first_name="Pia", last_name="Druck", email="pia@ca.de")
    assignment = TenantRoomAssignment.objects.create(
        tenant=tenant, room=room, moved_in=date(2025, 1, 1), moved_out=date(2025, 6, 30),
        key_received=date(2025, 1, 1), deposit_amount=Decimal("400.00"),
        deposit_iban="DE02 1203 0000 0000 2020 51",
    )

    c = Client()
    _login(c, "mv_pdf", groups=["ag.mietverwaltung"])
    # No Geschäftsführung in office: the letterhead footer can't be filled.
    resp = c.get(f"/assignments/{assignment.pk}/kaution/pdf/")
    assert resp.status_code == 302
    assert resp["Location"] == f"/assignments/{assignment.pk}/kaution/"

    _geschaeftsfuehrung()
    resp = c.get(f"/assignments/{assignment.pk}/kaution/pdf/", HTTP_ACCEPT_LANGUAGE="en")
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF-")
    assert resp["Cache-Control"] == "private, no-store"

    with translation.override("en"):
        # The UI breakdown is English for an English user ...
        assert calculate_deposit(assignment).items[0].label == "Room key not returned"
    with translation.override("de"):
        data = build_data(calculate_deposit(assignment), date(2025, 7, 1), show_iban=True)
    # ... the document stays German, with ISO dates.
    assert data["positionen"][0]["text"] == "Zimmerschlüssel nicht zurückgegeben (2025-01-01)"
    assert data["zeitraum"] == "2025-01-01 – 2025-06-30"
    assert data["datum"] == "2025-07-01"
    assert data["geschaeftsfuehrung"] == ["Erika Geschäftsführerin"]
    assert data["iban"] == "DE02 1203 0000 0000 2020 51"
    assert build_data(calculate_deposit(assignment), date(2025, 7, 1), show_iban=False)["iban"] is None


@pytest.mark.django_db
def test_finanzierung_sees_payout_iban_on_deposit_page(settings):
    _seed_costs()
    settings.TENANT_ROLE_GROUPS = {**ROLE_GROUPS, "belegium": ["ag.belegium"]}
    room = _room()
    tenant = Tenant.objects.create(first_name="Iba", last_name="N", email="iban@ca.de")
    assignment = TenantRoomAssignment.objects.create(
        tenant=tenant, room=room, moved_in=date(2025, 1, 1), deposit_amount=Decimal("400.00"),
        deposit_iban="DE02 1203 0000 0000 2020 51",
    )
    c = Client()
    _login(c, "fin_iban", groups=["ag.finanzierung"])
    assert "DE02 1203 0000 0000 2020 51" in c.get(f"/assignments/{assignment.pk}/kaution/").content.decode()


@pytest.mark.django_db
def test_settled_snapshot_labels_are_german_regardless_of_ui_language(settings):
    _seed_costs()
    settings.TENANT_ROLE_GROUPS = ROLE_GROUPS
    room = _room()
    tenant = Tenant.objects.create(first_name="Snap", last_name="Shot", email="snap@ca.de")
    assignment = TenantRoomAssignment.objects.create(
        tenant=tenant, room=room, moved_in=date(2025, 1, 1),
        key_received=date(2025, 1, 1), deposit_amount=Decimal("400.00"),
    )
    c = Client()
    _login(c, "mv_snap", groups=["ag.mietverwaltung"])
    resp = c.post(
        f"/assignments/{assignment.pk}/kaution/",
        {"settlement_action": "settle", "deposit_amount": "400.00"},
        HTTP_ACCEPT_LANGUAGE="en",
    )
    assert resp.status_code == 302
    settlement = DepositSettlement.objects.get(assignment=assignment)
    assert settlement.settled_items[0]["label"] == "Zimmerschlüssel nicht zurückgegeben"
    assert settlement.settled_items[0]["detail"] == "2025-01-01"
