from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, User
from django.contrib.sessions.models import Session
from django.test import Client
from django.utils import timezone

from app.models import UserSession


def _admin(username="admin"):
    user = User.objects.create_user(username=username, password="pw")
    group, _ = Group.objects.get_or_create(name="admins")
    user.groups.add(group)
    return user


def _live_session(key, username, when=None):
    Session.objects.create(
        session_key=key, session_data="",
        expire_date=timezone.now() + timedelta(days=1),
    )
    return UserSession.objects.create(
        session_key=key, username=username,
        ip_address="10.0.0.1", user_agent="Firefox",
        created_at=when or timezone.now(),
    )


@pytest.mark.django_db
def test_login_records_session_metadata():
    User.objects.create_user(username="alice", password="pw")
    client = Client()
    assert client.login(username="alice", password="pw")  # fires user_logged_in
    row = UserSession.objects.get(username="alice")
    assert row.session_key == client.session.session_key


@pytest.mark.django_db
def test_logout_ends_session_but_keeps_it_as_history():
    User.objects.create_user(username="alice", password="pw")
    client = Client()
    client.login(username="alice", password="pw")
    client.logout()
    row = UserSession.objects.get(username="alice")
    assert row.ended_at is not None and row.end_reason == "LOGOUT"


@pytest.mark.django_db
def test_session_management_requires_admin():
    client = Client()
    client.force_login(User.objects.create_user(username="nobody", password="pw"))
    assert client.get("/admin/sessions/").status_code == 403


@pytest.mark.django_db
def test_session_management_lists_live_sessions_only():
    _live_session("live-secret-session-key-12345678", "alice")
    # metadata with no matching Session row must not show up
    UserSession.objects.create(
        session_key="orphan", username="ghost", created_at=timezone.now()
    )
    client = Client()
    client.force_login(_admin())
    content = client.get("/admin/sessions/").content
    assert b"alice" in content
    assert b"ghost" not in content
    # Raw session cookie keys must never be leaked into HTML or revoke URLs.
    assert b"live-secret-session-key-12345678" not in content


@pytest.mark.django_db
def test_revoke_single_session():
    row = _live_session("k1", "alice")
    client = Client()
    client.force_login(_admin())
    resp = client.post(f"/admin/sessions/{row.pk}/revoke/")
    assert resp.status_code == 302
    assert not Session.objects.filter(session_key="k1").exists()
    assert UserSession.objects.get(session_key="k1").end_reason == "REVOKED"


@pytest.mark.django_db
def test_invalidate_all_sessions_of_user():
    _live_session("k1", "alice")
    _live_session("k2", "alice")
    _live_session("k3", "bob")
    client = Client()
    client.force_login(_admin())
    resp = client.post("/admin/sessions/user/alice/revoke/")
    assert resp.status_code == 302
    assert set(UserSession.objects.filter(username="alice").values_list("end_reason", flat=True)) == {"REVOKED"}
    assert not Session.objects.filter(session_key__in=["k1", "k2"]).exists()
    assert UserSession.objects.get(username="bob").ended_at is None  # untouched


@pytest.mark.django_db
def test_session_cookie_dies_with_browser_and_server_side_after_12h():
    from django.contrib.sessions.middleware import SessionMiddleware
    from django.http import HttpResponse
    from django.test import RequestFactory

    def view(request):
        request.session["touched"] = True
        return HttpResponse()

    request = RequestFactory().get("/")
    response = SessionMiddleware(view)(request)
    cookie = response.cookies["sessionid"]
    # No max-age/expires: a browser-session cookie.
    assert cookie["max-age"] == "" and cookie["expires"] == ""
    expire = Session.objects.get(session_key=cookie.value).expire_date
    assert abs(expire - (timezone.now() + timedelta(hours=12))) < timedelta(minutes=1)


@pytest.mark.django_db
def test_invalidate_all_ends_every_session():
    _live_session("k1", "alice")
    client = Client()
    admin = _admin()
    client.force_login(admin)
    client.post("/admin/invalidate-sessions/")
    assert not Session.objects.exists()
    assert set(UserSession.objects.values_list("end_reason", flat=True)) == {"REVOKED"}


@pytest.mark.django_db
def test_history_lists_ended_sessions_not_as_active():
    _live_session("live1", "alice")
    UserSession.objects.create(session_key="old1", username="bob", ip_address="10.9.9.9",
                               user_agent="Safari", created_at=timezone.now() - timedelta(days=2),
                               ended_at=timezone.now() - timedelta(days=1), end_reason="LOGOUT")
    client = Client()
    client.force_login(_admin())
    body = client.get("/admin/sessions/").content.decode()
    active, history = body.split('id="session-history"', 1)
    assert "alice" in active and "bob" not in active
    assert "bob" in history and "10.9.9.9" in history and "Abgemeldet" in history
