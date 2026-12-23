"""Every served file leaves one app.access line (CArtei#253)."""
import datetime
import logging
import logging.config
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse
from django.utils.timezone import now

from app.middleware import IMPERSONATED_USER_SESSION_KEY, IMPERSONATION_GROUP
from app.models import (
    Building, DatenschutzDocument, EnrollmentProof, Room, RoomDamage, RoomDamageLine, Tenant,
    TenantRoomAssignment, WG,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def lines(caplog):
    caplog.set_level(logging.INFO, logger="app.access")
    return lambda: [r.getMessage() for r in caplog.records if r.name == "app.access"]


def _person(uname, n, *groups):
    t = Tenant.objects.create(first_name=uname, last_name="X", email=f"{uname}@example.com",
                              intranet_username=uname, intranet_uuid=f"00000000-0000-0000-0000-0000000004{n:02d}",
                              profile_setup_completed_at=now())
    u = User.objects.create_user(username=uname, password="x")
    for g in groups:
        u.groups.add(Group.objects.get_or_create(name=g)[0])
    return t, u


@pytest.fixture
def scene():
    owner, owner_user = _person("ada_owner", 1)
    mv, mv_user = _person("mia_mv", 2, "ag.mietverwaltung")
    _, other_user = _person("olli_other", 3)
    room = Room.objects.create(wg=WG.objects.create(building=Building.objects.create(name="NB_AL"), name="1.01"),
                               name="1.01.1", size_sqm="11.00")
    a = TenantRoomAssignment.objects.create(tenant=owner, room=room, moved_in=datetime.date(2026, 1, 1))
    doc = DatenschutzDocument.objects.create(tenant=owner, file_name="Ada Owner datenschutz.pdf", file_data=b"%PDF",
                                             uploaded_at=now(), uploaded_by=owner, signed_at=datetime.date(2026, 1, 1))
    proof = EnrollmentProof.objects.create(tenant=owner, enrollment_type="STUDY", file_name="immat.pdf",
                                           file_data=b"%PDF", uploaded_at=now(), valid_until=datetime.date(2027, 3, 31))
    damage = RoomDamage.objects.create(room=room, line=RoomDamageLine.BODEN_FLECKEN, created_at=now(),
                                       created_by=mv, photo_name="fleck.jpg", photo_data=b"jpg")
    return dict(owner=owner, owner_user=owner_user, mv_user=mv_user, other_user=other_user,
                a=a, doc=doc, proof=proof, damage=damage, room=room)


def test_document_download(client, scene, lines):
    client.force_login(scene["owner_user"])
    o = scene["owner"]
    assert client.get(reverse("document_download", args=[o.pk, "datenschutz", scene["doc"].pk])).status_code == 200
    assert lines() == [f"event=file_access user=ada_owner kind=document type=datenschutz tenant={o.pk} doc={scene['doc'].pk}"]
    assert "Ada Owner" not in lines()[0]  # never the file name


def test_proof_download(client, scene, lines):
    client.force_login(scene["mv_user"])
    o = scene["owner"]
    assert client.get(reverse("enrollment_proof_download", args=[o.pk, scene["proof"].pk])).status_code == 200
    assert lines() == [f"event=file_access user=mia_mv kind=enrollment_proof tenant={o.pk} doc={scene['proof'].pk}"]


def test_damage_photo(client, scene, lines):
    client.force_login(scene["mv_user"])
    d = scene["damage"]
    r = client.get(reverse("damage_photo", args=["room", d.pk]))
    assert r.status_code == 200
    assert r["Content-Security-Policy"] == "sandbox"
    assert lines() == [f"event=file_access user=mia_mv kind=room_damage_photo damage={d.pk} room={scene['room'].pk}"]


def test_generated_pdfs(client, scene, lines, monkeypatch):
    from app.views import deposit, document
    monkeypatch.setattr(document.wgb, "build_data", lambda *a: {})
    monkeypatch.setattr(document.wgb, "render_pdf", lambda data: b"%PDF")
    monkeypatch.setattr(document, "generate_mailbox_list", lambda today: b"%PDF")
    monkeypatch.setattr(deposit, "calculate_deposit", lambda a: None)
    monkeypatch.setattr(deposit, "build_data", lambda *a, **k: {})
    monkeypatch.setattr(deposit, "render_deposit_pdf", lambda data: b"%PDF")
    client.force_login(scene["mv_user"])
    a = scene["a"]
    assert client.get(reverse("wohnungsgeberbescheinigung_download", args=[a.pk, "einzug"])).status_code == 200
    assert client.get(reverse("briefkastenliste_download")).status_code == 200
    assert client.get(reverse("deposit_pdf", args=[a.pk])).status_code == 200
    t = scene["owner"].pk
    assert lines() == [
        f"event=file_access user=mia_mv kind=wohnungsgeberbescheinigung vorgang=einzug assignment={a.pk} tenant={t}",
        "event=file_access user=mia_mv kind=briefkastenliste",
        f"event=file_access user=mia_mv kind=kautionsabrechnung assignment={a.pk} tenant={t}",
    ]


def test_denied_access_logs_nothing(client, scene, lines):
    client.force_login(scene["other_user"])
    o = scene["owner"]
    assert client.get(reverse("document_download", args=[o.pk, "datenschutz", scene["doc"].pk])).status_code == 403
    assert lines() == []


def test_impersonation_names_both(client, scene, lines):
    _, admin = _person("imp_admin", 4, IMPERSONATION_GROUP)
    client.force_login(admin)
    session = client.session
    session[IMPERSONATED_USER_SESSION_KEY] = scene["owner_user"].pk
    session.save()
    o = scene["owner"]
    assert client.get(reverse("document_download", args=[o.pk, "datenschutz", scene["doc"].pk])).status_code == 200
    assert lines()[0].startswith("event=file_access user=imp_admin as=ada_owner kind=document")


def test_production_config_keeps_app_info(capsys):
    from cartei.logging_config import LOGGING
    logging.config.dictConfig(LOGGING)
    try:
        logging.getLogger("app.access").info("event=file_access probe")
        logging.getLogger("django.template").info("django noise")
        err = capsys.readouterr().err
        assert "level=INFO logger=app.access event=file_access probe" in err
        assert "django noise" not in err
    finally:
        logging.config.dictConfig({"version": 1, "disable_existing_loggers": False})


@pytest.mark.django_db
def test_permission_denied_is_logged(caplog):
    user = User.objects.create_user("eve_nobody")
    c = Client()
    c.force_login(user)
    with caplog.at_level(logging.WARNING, logger="app.security"):
        assert c.get("/admin/permissions/").status_code == 403
    assert [r.getMessage() for r in caplog.records if r.name == "app.security"] == [
        "event=permission_denied user=eve_nobody method=GET path=/admin/permissions/"
    ]


@pytest.mark.django_db
def test_group_changes_are_logged(caplog):
    from app.auth import sync_user_groups
    user = User.objects.create_user("gus")
    user.groups.add(Group.objects.create(name="ag.old"))
    with caplog.at_level(logging.INFO, logger="app.auth"):
        sync_user_groups(user, {"ag.garten"})
        sync_user_groups(user, {"ag.garten"})  # unchanged: no line
    assert [r.getMessage() for r in caplog.records if r.name == "app.auth"] == [
        "event=groups_changed user=gus added=ag.garten removed=ag.old"
    ]


def test_version_answers_without_slash(client):
    assert client.get("/version").status_code == 200


def test_gunicorn_skips_health_checks_and_drops_query():
    import runpy
    conf = runpy.run_path(str(Path(__file__).resolve().parent.parent / "gunicorn.conf.py"))
    assert "%(U)s" in conf["access_log_format"] and "%(q)s" not in conf["access_log_format"]
    assert "%(h)s" not in conf["access_log_format"]
    calls = []
    logger = conf["AccessLogger"].__new__(conf["AccessLogger"])
    import gunicorn.glogging as g
    orig = g.Logger.access
    g.Logger.access = lambda self, *a: calls.append(a[2]["PATH_INFO"])
    try:
        for path in ("/version", "/version/", "/tenants/1/"):
            logger.access(None, None, {"PATH_INFO": path}, None)
    finally:
        g.Logger.access = orig
    assert calls == ["/tenants/1/"]
