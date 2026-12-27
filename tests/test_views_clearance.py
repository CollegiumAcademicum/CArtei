import datetime
import time

import pytest
from django.contrib.auth.models import Group, User
from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils.timezone import now

from app import clearance, stepup
from app.middleware import IMPERSONATED_USER_SESSION_KEY, IMPERSONATION_GROUP
from app.models import (
    ClearanceAction, ConfidentialityClearanceEvent, Tenant,
    VertraulichkeitserklaerungDocument,
)


def _user(username, group, uuid):
    t = Tenant.objects.create(
        first_name=username, last_name="Caller", email=f"{username}@example.com",
        intranet_username=username, intranet_uuid=uuid,
    )
    u = User.objects.create_user(username=username, password="x")
    u.groups.add(Group.objects.get_or_create(name=group)[0])
    return t, u


@pytest.fixture
def granter(db):
    return _user("granter", "cartei_grant_clearance", "00000000-0000-0000-0000-000000000101")


@pytest.fixture
def target(db):
    return Tenant.objects.create(
        first_name="Max", last_name="Muster", email="m@example.com",
        intranet_username="max_muster", intranet_uuid="00000000-0000-0000-0000-000000000102",
    )


def _doc(tenant, **kw):
    return VertraulichkeitserklaerungDocument.objects.create(
        tenant=tenant, signed_at=datetime.date(2026, 8, 1), uploaded_at=now(), uploaded_by=tenant, **kw
    )


@pytest.fixture
def spy(monkeypatch):
    calls = []
    monkeypatch.setattr("app.clearance.add_clearance_member", lambda uid: calls.append(uid))
    return calls


def _post(client, tenant, doc, stepped_up=True, **data):
    if stepped_up:
        _step_up(client)
    return client.post(
        reverse("clearance_grant", args=[tenant.pk, doc.pk]), data
    )


def _step_up(client, age=0):
    session = client.session
    session[stepup.SESSION_KEY] = int(time.time()) - age
    session.save()


def test_grant_creates_event_and_adds_group(client, granter, target, spy):
    caller, user = granter
    client.force_login(user)
    doc = _doc(target)
    r = _post(client, target, doc, confirm_name="Max Muster")
    assert r.status_code == 302
    assert r["Location"].endswith("#section-documents")
    ev = ConfidentialityClearanceEvent.objects.get()
    assert (ev.action, ev.actor_id, ev.document_id) == (ClearanceAction.GRANT, caller.pk, doc.pk)
    assert spy == ["max_muster"]


def test_regrant_on_approved_doc_writes_regrant(client, granter, target, spy):
    client.force_login(granter[1])
    doc = _doc(target)
    ConfidentialityClearanceEvent.objects.create(
        tenant=target, document=doc, action=ClearanceAction.GRANT, created_at=now()
    )
    _post(client, target, doc, confirm_name=" Max Muster ")
    assert ConfidentialityClearanceEvent.objects.filter(action=ClearanceAction.REGRANT).count() == 1
    assert spy == ["max_muster"]


@pytest.mark.parametrize("data", [{"confirm_name": "max muster"}, {"confirm_name": "Max"}, {}])
def test_grant_rejects_wrong_name(client, granter, target, spy, data):
    client.force_login(granter[1])
    doc = _doc(target)
    r = _post(client, target, doc, **data)
    assert r.status_code == 302
    assert not ConfidentialityClearanceEvent.objects.exists()
    assert spy == []
    assert any("Name stimmt nicht" in str(m) for m in get_messages(r.wsgi_request))


def test_grant_requires_granter(client, target, spy):
    _, mv = _user("mvonly", "ag.mietverwaltung", "00000000-0000-0000-0000-000000000103")
    client.force_login(mv)
    doc = _doc(target)
    assert _post(client, target, doc, confirm_name="Max Muster").status_code == 403
    assert not ConfidentialityClearanceEvent.objects.exists()
    assert spy == []


def test_grant_refuses_revoked_foreign_or_accountless(client, granter, target, spy):
    client.force_login(granter[1])
    revoked = _doc(target, revoked_at=now(), revoked_note="x")
    r = _post(client, target, revoked, confirm_name="Max Muster")
    assert r.status_code == 302

    other = Tenant.objects.create(
        first_name="Ot", last_name="Her", email="o@example.com",
        intranet_username="other", intranet_uuid="00000000-0000-0000-0000-000000000104",
    )
    foreign = _doc(other)
    assert _post(client, target, foreign, confirm_name="Max Muster").status_code == 404

    nouser = Tenant.objects.create(first_name="No", last_name="Account", email="n@example.com")
    doc = _doc(nouser)
    r = _post(client, nouser, doc, confirm_name="No Account")
    assert r.status_code == 302
    assert not ConfidentialityClearanceEvent.objects.exists()
    assert spy == []


def test_grant_blocked_while_impersonating(client, granter, target, spy):
    # A non-granter impersonator cannot impersonate a granter at all (middleware rejects it).
    _, real = _user("imp", IMPERSONATION_GROUP, "00000000-0000-0000-0000-000000000105")
    client.force_login(real)
    session = client.session
    session[IMPERSONATED_USER_SESSION_KEY] = granter[1].pk
    session.save()
    doc = _doc(target)
    assert _post(client, target, doc, confirm_name="Max Muster").status_code == 403
    assert IMPERSONATED_USER_SESSION_KEY not in client.session
    assert not ConfidentialityClearanceEvent.objects.exists()
    assert spy == []


def test_grant_ipa_failure_writes_nothing(client, granter, target, monkeypatch):
    def boom(uid):
        raise clearance.ClearanceIPAError("IPA down")
    monkeypatch.setattr("app.clearance.add_clearance_member", boom)
    client.force_login(granter[1])
    doc = _doc(target)
    r = _post(client, target, doc, confirm_name="Max Muster")
    assert r.status_code == 302
    assert not ConfidentialityClearanceEvent.objects.exists()
    assert any("IPA down" in str(m) for m in get_messages(r.wsgi_request))


def _broken_event_create(monkeypatch):
    def boom(**kw):
        raise RuntimeError("DB down")
    monkeypatch.setattr(ConfidentialityClearanceEvent.objects, "create", boom)


def test_grant_db_failure_never_reaches_ipa(client, granter, target, spy, monkeypatch):
    client.force_login(granter[1])
    doc = _doc(target)
    _broken_event_create(monkeypatch)
    with pytest.raises(RuntimeError):
        _post(client, target, doc, confirm_name="Max Muster")
    assert spy == []


# --- revoke (Task 5) ---

@pytest.fixture
def rm_spy(monkeypatch):
    calls = []
    monkeypatch.setattr("app.clearance.remove_clearance_member", lambda uid: calls.append(uid))
    return calls


def _approve(tenant, doc):
    ConfidentialityClearanceEvent.objects.create(
        tenant=tenant, document=doc, action=ClearanceAction.GRANT, created_at=now()
    )


def _revoke(client, tenant, doc, dtype="vertraulichkeitserklaerung", note="weg"):
    return client.post(
        reverse("document_revoke", args=[tenant.pk, dtype, doc.pk]), {"revoked_note": note}
    )


def test_revoke_approved_removes_group_and_logs_event(client, granter, target, rm_spy):
    caller, user = granter
    client.force_login(user)
    doc = _doc(target)
    _approve(target, doc)
    assert _revoke(client, target, doc).status_code == 302
    doc.refresh_from_db()
    assert doc.revoked_at is not None and doc.revoked_note == "weg"
    assert rm_spy == ["max_muster"]
    ev = ConfidentialityClearanceEvent.objects.get(action=ClearanceAction.REVOKE)
    assert (ev.actor_id, ev.document_id, ev.tenant_id) == (caller.pk, doc.pk, target.pk)


def test_revoke_pending_does_not_touch_group(client, granter, target, rm_spy):
    client.force_login(granter[1])
    doc = _doc(target)
    _revoke(client, target, doc)
    doc.refresh_from_db()
    assert doc.revoked_at is not None
    assert rm_spy == []
    assert not ConfidentialityClearanceEvent.objects.exists()


def test_granter_may_revoke_ve_but_not_other_types(client, granter, target, rm_spy):
    from app.models import DatenschutzDocument
    client.force_login(granter[1])
    ds = DatenschutzDocument.objects.create(
        tenant=target, signed_at=datetime.date(2026, 8, 1), uploaded_at=now(), uploaded_by=target
    )
    assert _revoke(client, target, ds, dtype="datenschutz").status_code == 403
    ds.refresh_from_db()
    assert ds.revoked_at is None


def test_revoke_ipa_failure_keeps_doc(client, granter, target, monkeypatch):
    def boom(uid):
        raise clearance.ClearanceIPAError("IPA down")
    monkeypatch.setattr("app.clearance.remove_clearance_member", boom)
    client.force_login(granter[1])
    doc = _doc(target)
    _approve(target, doc)
    r = _revoke(client, target, doc)
    assert r.status_code == 302
    doc.refresh_from_db()
    assert doc.revoked_at is None
    assert not ConfidentialityClearanceEvent.objects.filter(action=ClearanceAction.REVOKE).exists()
    assert any("IPA down" in str(m) for m in get_messages(r.wsgi_request))


def test_revoke_db_failure_never_reaches_ipa(client, granter, target, rm_spy, monkeypatch):
    client.force_login(granter[1])
    doc = _doc(target)
    _approve(target, doc)
    _broken_event_create(monkeypatch)
    with pytest.raises(RuntimeError):
        _revoke(client, target, doc)
    assert rm_spy == []
    doc.refresh_from_db()
    assert doc.revoked_at is None


def test_revoke_with_second_approved_fails_loudly(client, granter, target, rm_spy, caplog):
    client.force_login(granter[1])
    doc, other = _doc(target), _doc(target)
    _approve(target, doc)
    _approve(target, other)
    r = _revoke(client, target, doc)
    assert rm_spy == ["max_muster"]
    msgs = list(get_messages(r.wsgi_request))
    assert any(m.level_tag == "error" and "weitere bestätigte" in str(m) for m in msgs)
    doc.refresh_from_db()
    assert doc.revoked_at is not None
    assert any(rec.levelname == "ERROR" and str(target.pk) in rec.getMessage() for rec in caplog.records)


def test_revoke_accountless_tenant_db_only(client, granter, rm_spy):
    client.force_login(granter[1])
    nouser = Tenant.objects.create(first_name="No", last_name="Account", email="n@example.com")
    doc = _doc(nouser)
    _approve(nouser, doc)
    _revoke(client, nouser, doc)
    doc.refresh_from_db()
    assert doc.revoked_at is not None
    assert rm_spy == []
    assert ConfidentialityClearanceEvent.objects.filter(action=ClearanceAction.REVOKE).exists()


def test_revoke_approved_blocked_while_impersonating(client, granter, target, rm_spy):
    _, mv_user = _user("mv_imp_target", "ag.mietverwaltung", "00000000-0000-0000-0000-000000000106")
    _, real = _user("imp", IMPERSONATION_GROUP, "00000000-0000-0000-0000-000000000105")
    client.force_login(real)
    session = client.session
    session[IMPERSONATED_USER_SESSION_KEY] = mv_user.pk
    session.save()
    doc = _doc(target)
    _approve(target, doc)
    assert _revoke(client, target, doc).status_code == 403
    doc.refresh_from_db()
    assert doc.revoked_at is None
    assert not ConfidentialityClearanceEvent.objects.filter(action=ClearanceAction.REVOKE).exists()
    assert rm_spy == []


def test_grant_name_compare_strips_stored_whitespace(client, granter, spy):
    client.force_login(granter[1])
    t = Tenant.objects.create(
        first_name=" Max ", last_name="Muster  ", email="ws@example.com",
        intranet_username="max_ws", intranet_uuid="00000000-0000-0000-0000-000000000199",
    )
    _post(client, t, _doc(t), confirm_name="Max Muster")
    assert spy == ["max_ws"]


def test_review_js_pdf_never_uses_pip():
    """PDFs can't render in a PiP iframe (X-Frame-Options/CSP sandbox on the
    download), so they always open in a popup; PiP is images-only + falls back."""
    from pathlib import Path

    js = (Path(__file__).resolve().parent.parent / "app/static/app/clearance_review.js").read_text()
    assert "kind === 'pdf' ||" in js
    assert "createElement('iframe')" not in js and "'iframe'" not in js
    assert ".catch(function() { popup(src); })" in js
    assert "window.open(src, 'clearance-review', 'popup,width=520,height=720')" in js


def test_grant_without_passkey_step_up_goes_to_keycloak(client, granter, target, spy):
    caller, user = granter
    client.force_login(user)
    doc = _doc(target)
    r = _post(client, target, doc, stepped_up=False, confirm_name="Max Muster")
    assert r.status_code == 302
    assert r["Location"].startswith(reverse("stepup_start") + "?next=")
    assert "%23section-documents" in r["Location"]
    assert spy == [] and not ConfidentialityClearanceEvent.objects.exists()


def test_grant_with_stale_step_up_goes_to_keycloak(client, granter, target, spy):
    caller, user = granter
    client.force_login(user)
    doc = _doc(target)
    _step_up(client, age=5 * 60 + 1)
    r = _post(client, target, doc, stepped_up=False, confirm_name="Max Muster")
    assert r["Location"].startswith(reverse("stepup_start"))
    assert spy == []


def test_grant_checks_name_before_step_up(client, granter, target, spy):
    caller, user = granter
    client.force_login(user)
    r = _post(client, target, _doc(target), stepped_up=False, confirm_name="falsch")
    assert not r["Location"].startswith(reverse("stepup_start"))


def test_dev_bypass_only_with_debug(client, granter, target, spy, settings):
    caller, user = granter
    client.force_login(user)
    settings.CARTEI_STEPUP_DEV_BYPASS = True
    settings.DEBUG = False
    r = _post(client, target, _doc(target), stepped_up=False, confirm_name="Max Muster")
    assert r["Location"].startswith(reverse("stepup_start")) and spy == []


def test_grant_dialog_submits_natively_for_keycloak_redirect():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "app/templates/app/tenant_detail.html").read_text()
    form = html[html.index('id="clearance-dialog"'):]
    form = form[form.index("<form"):form.index(">", form.index("<form"))]
    assert "data-no-swap" in form


def _page(client, tenant):
    return client.get(reverse("tenant_detail", args=[tenant.pk])).content.decode()


def test_grant_returns_to_scroll_position(client, granter, target, spy):
    caller, user = granter
    client.force_login(user)
    doc = _doc(target)
    r = _post(client, target, doc, confirm_name="Max Muster", scroll_y="1234", open_state="9:0,3,4")
    assert r["Location"] == reverse("tenant_detail", args=[target.pk])  # no anchor jump
    html = _page(client, target)
    assert 'data-resume-scroll="1234"' in html and "data-resume-grant" not in html
    assert 'data-resume-open="9:0,3,4"' in html
    assert 'data-resume-scroll' not in _page(client, target)  # one use


def test_step_up_return_reopens_dialog(client, granter, target, spy):
    caller, user = granter
    client.force_login(user)
    doc = _doc(target)
    grant_url = reverse("clearance_grant", args=[target.pk, doc.pk])
    r = _post(client, target, doc, stepped_up=False, confirm_name="Max Muster", scroll_y="800",
              open_state="9:2")
    assert r["Location"].startswith(reverse("stepup_start"))
    assert spy == []
    _step_up(client)  # what /stepup/callback/ records after the passkey
    html = _page(client, target)
    assert 'data-resume-scroll="800"' in html and f'data-resume-grant="{grant_url}"' in html
    assert 'data-resume-open="9:2"' in html
    assert "Passkey bestätigt" in html


def test_cancelled_step_up_restores_position_only(client, granter, target, spy):
    caller, user = granter
    client.force_login(user)
    _post(client, target, _doc(target), stepped_up=False, confirm_name="Max Muster", scroll_y="800")
    html = _page(client, target)  # back without a passkey login
    assert 'data-resume-scroll="800"' in html and "data-resume-grant" not in html


def test_resume_is_per_tenant_and_validated(rf, client, db):
    req = rf.get("/")
    req.session = client.session
    assert not clearance.remember_position(req, 1, "nope")
    assert not clearance.remember_position(req, 1, None)
    assert clearance.remember_position(req, 1, "-5")
    assert clearance.pop_resume(req, 2, True) is None  # other tenant's page: dropped
    assert clearance.pop_resume(req, 1, True) is None
    clearance.remember_position(req, 1, "99999999", grant_url="/x/")
    assert clearance.pop_resume(req, 1, True) == {"tenant": 1, "scroll_y": 10**6, "grant_url": "/x/",
                                                  "open_state": None}


@pytest.mark.parametrize("state,kept", [
    ("9:0,3,4", "9:0,3,4"), ("9:", "9:"), ("0:", "0:"),
    ("9:0;alert(1)", None), ('9:1" onload="x', None), ("abc", None), ("", None), (None, None),
    ("9:" + ",".join(["1"] * 1100), None),  # over 2000 chars
])
def test_open_state_is_validated(rf, client, db, state, kept):
    req = rf.get("/")
    req.session = client.session
    clearance.remember_position(req, 1, "10", open_state=state)
    assert clearance.pop_resume(req, 1, False)["open_state"] == kept


def test_grant_form_sends_card_state():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "app"
    html = (root / "templates/app/tenant_detail.html").read_text()
    js = (root / "static/app/clearance_review.js").read_text()
    assert '<input type="hidden" name="open_state">' in html
    assert "input[name=open_state]" in js and "resumeOpen" in js
