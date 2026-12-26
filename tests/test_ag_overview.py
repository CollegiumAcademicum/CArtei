import uuid
from datetime import date, timedelta

import ldap
import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse

from app import ldap_utils
from app.models import Tenant


def _person(username, first, last, manager=False):
    return {"username": username, "first_name": first, "last_name": last, "email": "", "uuid": "", "manager": manager}


GROUPS = [
    {"cn": "ag.garten", "description": "AG Garten", "members": [
        _person("sam_test", "Sam", "Test"), _person("lea_test", "Lea", "Amtlich", manager=True),
        _person("ohne_akte", "Olga", "<b>Extern</b>")]},
    {"cn": "gr.vorstand", "description": "", "members": []},
    {"cn": "in.kino", "description": "Kino", "members": [_person("lea_test", "Lea", "Amtlich")]},
]


def _tenant(username, first, last, **kw):
    return Tenant.objects.create(first_name=first, last_name=last, email=f"{first}@example.com",
                                 intranet_username=username, intranet_uuid=uuid.uuid4(), **kw)


@pytest.fixture
def people(db, monkeypatch):
    monkeypatch.setattr(ldap_utils, "list_working_groups", lambda: GROUPS)
    return {"lea": _tenant("lea_test", "Lea", "Amtlich", preferred_name="Lea Lieblingsname"),
            "sam": _tenant("sam_test", "Sam", "Test"),
            "ida": _tenant("ida_test", "Ida", "Alleine")}


def _login(client, *groups):
    u = User.objects.create_user(username="lea_test", password="x")
    for g in groups:
        u.groups.add(Group.objects.get_or_create(name=g)[0])
    client.force_login(u)


def test_needs_login(client, db):
    assert client.get(reverse("ag_overview")).status_code == 302


def test_members_link_to_their_record(client, people):
    _login(client)
    html = client.get(reverse("ag_overview")).content.decode()
    for key in ("lea", "sam"):
        assert f'href="{people[key].get_absolute_url()}"' in html
    assert "Lea Lieblingsname" in html and "AG Garten" in html and "gr.vorstand" in html


def test_account_without_record_is_plain_and_escaped(client, people):
    _login(client)
    html = client.get(reverse("ag_overview")).content.decode()
    assert "Olga &lt;b&gt;Extern&lt;/b&gt;" in html and "<b>Extern" not in html


def test_groups_come_in_sections_with_managers_marked(client, people):
    _login(client)
    sections = client.get(reverse("ag_overview")).context["sections"]
    assert [[g["cn"] for g in s["groups"]] for s in sections] == [["ag.garten"], ["in.kino"], ["gr.vorstand"]]
    garten = sections[0]["groups"][0]["members"]
    assert [(m["name"], m["manager"]) for m in garten] == [
        ("Lea Lieblingsname", True), ("Olga <b>Extern</b>", False), ("Sam Test", False)]


@pytest.mark.parametrize("group, sees", [(None, False), ("ag.garten", False), ("gr.cluster", True), ("admins", True)])
def test_people_without_group_only_for_cluster_and_admins(client, people, monkeypatch, group, sees):
    gone = _tenant("weg_test", "Willi", "Weg")
    monkeypatch.setattr("app.views.ag_membership.active_tenants", lambda: Tenant.objects.exclude(pk=gone.pk))
    _login(client, *([group] if group else []))
    r = client.get(reverse("ag_overview"))
    html = r.content.decode()
    assert r.context["without_group"] == ([people["ida"]] if sees else None)
    assert r.context["without_group_no_room"] == ([gone] if sees else None)
    for t in (people["ida"], gone):
        assert (t.get_absolute_url() in html) is sees
    # people without a room stay hidden until the box is ticked
    assert ('id="ag-overview-no-room-list" hidden' in html) is sees


@pytest.mark.parametrize("group, sees", [(None, False), ("gr.cluster", False), ("ag.mietverwaltung", True), ("admins", True)])
def test_real_name_like_in_the_tenant_list(client, people, group, sees):
    _login(client, *([group] if group else []))
    overview = client.get(reverse("ag_overview")).content.decode()
    tenants = client.get(reverse("tenant_list") + "?residents=all").content.decode()
    for html in (overview, tenants):
        assert "Lea Lieblingsname" in html
        assert ("(Lea Amtlich)" in html) is sees
    assert ("Amtlich" in overview) is sees  # not in the search data either
    # usernames contain the real name, so the same people see them
    main = overview[overview.index('class="ag-overview-section"'):]
    for username in ("lea_test", "ohne_akte"):
        assert (f"({username})" in main) is sees
        assert (username in main) is sees


def test_ldap_error_is_shown_not_an_empty_list(client, people, monkeypatch):
    def broken():
        raise ldap.SERVER_DOWN
    monkeypatch.setattr(ldap_utils, "list_working_groups", broken)
    _login(client, "admins")
    r = client.get(reverse("ag_overview"))
    assert r.status_code == 502
    assert "Gruppenliste aus LDAP nicht lesbar." in r.content.decode()
    assert "Ohne AG" not in r.content.decode()


def test_dashboard_links_to_the_overview(client, people):
    _login(client)
    assert reverse("ag_overview") in client.get(reverse("dashboard")).content.decode()


def test_list_working_groups(monkeypatch, settings):
    settings.LDAP_GROUPS_BASE = "cn=groups,dc=x"
    settings.LDAP_USER_SEARCH_BASE = "cn=users,dc=x"

    class Conn:
        def search_s(self, base, scope, flt, attrs):
            if base == settings.LDAP_GROUPS_BASE:
                assert flt == "(|(cn=ag.*)(cn=gr.*)(cn=in.*))"
                return [("cn=in.kino,cn=groups,dc=x", {"cn": [b"in.kino"]}),
                        ("cn=ag.garten,cn=groups,dc=x", {"cn": [b"ag.garten"], "description": ["Gärten".encode()],
                                                         "memberManager": [b"uid=lea,cn=users,dc=x"]}),
                        (None, ["ldap://referral"])]
            return [("uid=lea,cn=users,dc=x", {"uid": [b"lea"], "givenName": [b"Lea"], "sn": [b"T"],
                                               "memberOf": [b"cn=AG.Garten,cn=groups,dc=x", b"cn=wg.3.10,cn=groups,dc=x"]}),
                    ("uid=sam,cn=users,dc=x", {"uid": [b"sam"], "memberOf": [b"cn=ag.garten,cn=groups,dc=x", b"cn=in.kino,cn=groups,dc=x"]}),
                    ("uid=bot,cn=users,dc=x", {"uid": [b"bot"], "memberOf": [b"cn=ag.garten,cn=groups,dc=x", b"cn=Service_Accounts,cn=groups,dc=x"]}),
                    (None, ["ldap://referral"])]

    monkeypatch.setattr(ldap_utils, "_connect", Conn)
    groups = ldap_utils.list_working_groups()
    assert [(g["cn"], g["description"], [(m["username"], m["manager"]) for m in g["members"]]) for g in groups] == [
        ("ag.garten", "Gärten", [("lea", True), ("sam", False)]), ("in.kino", "", [("sam", False)])]
