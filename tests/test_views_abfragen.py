import uuid
from datetime import date, timedelta
import pytest
from unittest.mock import patch
from django.contrib.auth.models import User, Group
from django.test import Client


def _open_abfrage():
    from app.models import AGAbfrage
    today = date.today()
    return AGAbfrage.objects.create(
        date=today,
        label="Test Abfrage",
        ends_at=today + timedelta(days=7),
        grace_ends_at=today + timedelta(days=14),
    )


def _closed_abfrage():
    from app.models import AGAbfrage
    today = date.today()
    return AGAbfrage.objects.create(
        date=today - timedelta(days=30),
        ends_at=today - timedelta(days=15),
        grace_ends_at=today - timedelta(days=8),
    )


def _user_in_group(username, *group_names):
    user = User.objects.create_user(username=username, password="pw")
    for name in group_names:
        g, _ = Group.objects.get_or_create(name=name)
        user.groups.add(g)
    return user


@pytest.mark.django_db
def test_list_requires_login():
    client = Client()
    response = client.get("/abfragen/")
    assert response.status_code == 302
    assert "/login/" in response["Location"]


@pytest.mark.django_db
def test_list_shows_abfragen():
    _open_abfrage()
    client = Client()
    client.force_login(User.objects.create_user(username="viewer"))
    response = client.get("/abfragen/")
    assert response.status_code == 200
    assert b"Test Abfrage" in response.content


@pytest.mark.django_db
def test_new_abfrage_requires_privileged():
    client = Client()
    client.force_login(User.objects.create_user(username="nobody"))
    response = client.post("/abfragen/new/", {
        "date": "2024-09-01",
        "label": "Test",
        "ends_at": "2024-09-30",
        "grace_ends_at": "2024-10-07",
    })
    assert response.status_code == 403


@pytest.mark.django_db
def test_new_abfrage_creates_and_redirects():
    client = Client()
    client.force_login(_user_in_group("clusteruser", "gr.cluster"))
    response = client.post("/abfragen/new/", {
        "date": "2024-09-01",
        "label": "Q3 2024",
        "ends_at": "2024-09-30",
        "grace_ends_at": "2024-10-07",
    })
    assert response.status_code == 302
    from app.models import AGAbfrage
    assert AGAbfrage.objects.filter(label="Q3 2024").exists()


@pytest.mark.django_db
def test_ag_edit_denies_wrong_ag():
    abfrage = _open_abfrage()
    user = _user_in_group("kueche_user", "ag.kueche")
    client = Client()
    client.force_login(user)
    # User is in ag.kueche but tries to edit ag.garten
    response = client.get(f"/abfragen/{abfrage.pk}/ag/ag.garten/")
    assert response.status_code == 403


@pytest.mark.django_db
def test_ag_edit_allows_own_ag():
    abfrage = _open_abfrage()
    user = _user_in_group("kueche_user2", "ag.kueche")
    client = Client()
    client.force_login(user)

    fake_members = [{"username": "kueche_user2", "first_name": "K", "last_name": "U", "email": "k@ca.de", "uuid": str(uuid.uuid4())}]
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=fake_members):
        response = client.get(f"/abfragen/{abfrage.pk}/ag/ag.kueche/")
    assert response.status_code == 200


@pytest.mark.django_db
def test_ag_edit_closed_returns_closed_page():
    abfrage = _closed_abfrage()
    user = _user_in_group("kueche_user3", "ag.kueche")
    client = Client()
    client.force_login(user)

    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        response = client.get(f"/abfragen/{abfrage.pk}/ag/ag.kueche/")
    assert response.status_code == 200
    assert b"geschlossen" in response.content


@pytest.mark.django_db
def test_ag_edit_post_saves_result():
    from app.models import AGAbfrage, AGAbfrageResult, Tenant
    abfrage = _open_abfrage()
    tenant = Tenant.objects.create(
        first_name="T", last_name="U", email="tu@ca.de",
        intranet_username="tu_post", intranet_uuid=uuid.uuid4(),
    )
    user = _user_in_group("tu_post", "ag.kueche")
    client = Client()
    client.force_login(user)

    fake_members = [{"username": "tu_post", "first_name": "T", "last_name": "U", "email": "tu@ca.de", "uuid": str(tenant.intranet_uuid)}]
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=fake_members):
        response = client.post(
            f"/abfragen/{abfrage.pk}/ag/ag.kueche/",
            {f"status_{tenant.pk}": "AKTIV", f"note_{tenant.pk}": "Good work"},
        )

    assert response.status_code == 302
    result = AGAbfrageResult.objects.get(abfrage=abfrage, tenant=tenant, ag_name="ag.kueche")
    assert result.status == "AKTIV"
    assert result.note == "Good work"


@pytest.mark.django_db
def test_ag_edit_post_saves_arbitrary_tenant():
    # A tenant who is NOT an LDAP member of the AG can still be recorded via the picker.
    from app.models import AGAbfrageResult, Tenant
    abfrage = _open_abfrage()
    editor = _user_in_group("editor_arb", "ag.kueche")
    outsider = Tenant.objects.create(
        first_name="Out", last_name="Sider", email="out@ca.de",
        intranet_username="outsider", intranet_uuid=uuid.uuid4(),
    )
    client = Client()
    client.force_login(editor)

    # LDAP returns no members — the outsider is added purely via the arbitrary picker.
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        response = client.post(
            f"/abfragen/{abfrage.pk}/ag/ag.kueche/",
            {f"status_{outsider.pk}": "IM_GESPRAECH", f"note_{outsider.pk}": "extern"},
        )
        assert response.status_code == 302
        result = AGAbfrageResult.objects.get(abfrage=abfrage, tenant=outsider, ag_name="ag.kueche")
        assert result.status == "IM_GESPRAECH"
        assert result.note == "extern"

        # Reappears on reload even though the tenant is not an LDAP member.
        get = client.get(f"/abfragen/{abfrage.pk}/ag/ag.kueche/")
    assert b"Out Sider" in get.content
    assert f'name="status_{outsider.pk}"'.encode() in get.content


@pytest.mark.django_db
def test_ag_edit_post_saves_health():
    from app.models import AGAbfrageHealth
    abfrage = _open_abfrage()
    user = _user_in_group("health_user", "ag.kueche")
    client = Client()
    client.force_login(user)

    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        response = client.post(
            f"/abfragen/{abfrage.pk}/ag/ag.kueche/",
            {"health": "KRITISCH", "health_note": "kaum noch Leute"},
        )
    assert response.status_code == 302
    h = AGAbfrageHealth.objects.get(abfrage=abfrage, ag_name="ag.kueche")
    assert h.health == "KRITISCH"
    assert h.note == "kaum noch Leute"


@pytest.mark.django_db
def test_ag_edit_shows_health_slider():
    abfrage = _open_abfrage()
    user = _user_in_group("slider_user", "ag.kueche")
    client = Client()
    client.force_login(user)
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        response = client.get(f"/abfragen/{abfrage.pk}/ag/ag.kueche/")
    assert b"ca-slider" in response.content
    assert b'name="health"' in response.content


@pytest.mark.django_db
def test_detail_shows_ag_health_badge():
    from app.models import AGAbfrageHealth, AGAbfrageResult, Tenant
    abfrage = _open_abfrage()
    tenant = Tenant.objects.create(
        first_name="D", last_name="T", email="dt@ca.de",
        intranet_username="dt_detail", intranet_uuid=uuid.uuid4(),
    )
    AGAbfrageResult.objects.create(abfrage=abfrage, ag_name="ag.kueche", tenant=tenant, status="AKTIV")
    AGAbfrageHealth.objects.create(abfrage=abfrage, ag_name="ag.kueche", health="TOT")

    client = Client()
    client.force_login(_user_in_group("cluster_detail", "gr.cluster"))
    response = client.get(f"/abfragen/{abfrage.pk}/")
    assert response.status_code == 200
    assert b"badge-TOT" in response.content


@pytest.mark.django_db
def test_initiative_edit_allowed():
    abfrage = _open_abfrage()
    user = _user_in_group("in_user", "in.gemeinschaft")
    client = Client()
    client.force_login(user)
    fake_members = [{"username": "in_user", "first_name": "I", "last_name": "N", "email": "i@ca.de", "uuid": str(uuid.uuid4())}]
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=fake_members):
        response = client.get(f"/abfragen/{abfrage.pk}/ag/in.gemeinschaft/")
    assert response.status_code == 200


@pytest.mark.django_db
def test_list_shows_user_groups_for_open_abfrage():
    _open_abfrage()
    user = _user_in_group("multi_user", "ag.kueche", "in.gemeinschaft")
    client = Client()
    client.force_login(user)
    response = client.get("/abfragen/")
    assert response.status_code == 200
    assert b"ag.kueche" in response.content
    assert b"in.gemeinschaft" in response.content


@pytest.mark.django_db
def test_tenants_view_requires_privileged():
    abfrage = _open_abfrage()
    user = User.objects.create_user(username="nobody2")
    client = Client()
    client.force_login(user)
    response = client.get(f"/abfragen/{abfrage.pk}/tenants/")
    assert response.status_code == 403


# --- Cluster is read-only on AGs it isn't in (CArtei#36) ----------------------

def _rated(abfrage, ag_name="ag.garten"):
    from app.models import AGAbfrageResult, Tenant
    t = Tenant.objects.create(
        first_name="Rita", last_name="Rated", email="rr@ca.de",
        intranet_username="rita_rated", intranet_uuid=uuid.uuid4(),
    )
    AGAbfrageResult.objects.create(abfrage=abfrage, ag_name=ag_name, tenant=t,
                                   status="NICHT_AUSREICHEND", note="selten da")
    return t


@pytest.mark.django_db
def test_cluster_non_member_sees_readonly():
    abfrage = _open_abfrage()
    _rated(abfrage)
    client = Client()
    client.force_login(_user_in_group("cl_ro", "gr.cluster"))
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        r = client.get(f"/abfragen/{abfrage.pk}/ag/ag.garten/")
    html = r.content.decode()
    assert r.status_code == 200
    assert 'id="ag-edit-form"' not in html
    assert "Rita Rated" in html and "nicht ausreichend" in html and "selten da" in html


@pytest.mark.django_db
def test_cluster_non_member_post_forbidden():
    from app.models import AGAbfrageResult
    abfrage = _open_abfrage()
    t = _rated(abfrage)
    client = Client()
    client.force_login(_user_in_group("cl_post", "gr.cluster"))
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        r = client.post(f"/abfragen/{abfrage.pk}/ag/ag.garten/", {f"status_{t.pk}": "AKTIV"})
    assert r.status_code == 403
    assert AGAbfrageResult.objects.get(tenant=t).status == "NICHT_AUSREICHEND"


@pytest.mark.django_db
def test_cluster_member_of_ag_can_edit():
    abfrage = _open_abfrage()
    client = Client()
    client.force_login(_user_in_group("cl_mem", "gr.cluster", "ag.garten"))
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        r = client.get(f"/abfragen/{abfrage.pk}/ag/ag.garten/")
    assert 'id="ag-edit-form"' in r.content.decode()


@pytest.mark.django_db
def test_cluster_cannot_edit_closed_abfrage():
    abfrage = _closed_abfrage()
    t = _rated(abfrage)
    client = Client()
    client.force_login(_user_in_group("cl_closed", "gr.cluster"))
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        r = client.post(f"/abfragen/{abfrage.pk}/ag/ag.garten/", {f"status_{t.pk}": "AKTIV"})
    assert r.status_code == 403


@pytest.mark.django_db
def test_admin_cannot_edit_closed_abfrage():
    # Closed means closed: nobody edits, not even admins. Admins view read-only.
    from app.models import AGAbfrageResult
    abfrage = _closed_abfrage()
    t = _rated(abfrage)
    client = Client()
    client.force_login(_user_in_group("adm_closed", "admins"))
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        r = client.post(f"/abfragen/{abfrage.pk}/ag/ag.garten/", {f"status_{t.pk}": "AKTIV"})
        get = client.get(f"/abfragen/{abfrage.pk}/ag/ag.garten/")
    assert r.status_code == 403
    assert AGAbfrageResult.objects.get(tenant=t).status == "NICHT_AUSREICHEND"
    html = get.content.decode()
    assert 'id="ag-edit-form"' not in html and "Rita Rated" in html


@pytest.mark.django_db
def test_delete_confirmation_label_is_not_js_escaped():
    # escapejs belongs in JS strings only; in an HTML attribute "-" would show
    # (and have to be typed) as -.
    abfrage = _open_abfrage()
    abfrage.label = "Demo-Abfrage"
    abfrage.save()
    client = Client()
    client.force_login(_user_in_group("admin_escape", "admins"))
    listing = client.get("/abfragen/").content.decode()
    detail = client.get(f"/abfragen/{abfrage.pk}/").content.decode()
    assert 'data-delete-label="Demo-Abfrage"' in listing
    assert 'placeholder="Demo-Abfrage"' in detail


@pytest.mark.django_db
def test_list_renders_stack_table_with_labels():
    _open_abfrage()
    client = Client()
    client.force_login(_user_in_group("stack_list", "ag.kueche"))
    html = client.get("/abfragen/").content.decode()
    assert "ca-stack-table" in html
    assert 'data-label="Status"' in html


@pytest.mark.django_db
def test_ag_edit_rows_and_template_are_stack_cards():
    # Rows added client-side from #ag-row-tpl must get the same mobile card
    # layout as the server-rendered ones.
    from app.models import Tenant
    abfrage = _open_abfrage()
    Tenant.objects.create(first_name="K", last_name="U", email="k@ca.de",
                          intranet_username="stack_user", intranet_uuid=uuid.uuid4())
    client = Client()
    client.force_login(_user_in_group("stack_user", "ag.kueche"))
    fake_members = [{"username": "stack_user", "first_name": "K", "last_name": "U", "email": "k@ca.de", "uuid": str(uuid.uuid4())}]
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=fake_members):
        html = client.get(f"/abfragen/{abfrage.pk}/ag/ag.kueche/").content.decode()
    rows, tpl = html.split('id="ag-row-tpl"', 1)
    assert "ca-stack-table" in rows
    assert 'data-label="Status"' in rows.split('id="ag-rows"', 1)[1]
    assert 'data-label="Status"' in tpl.split("</template>", 1)[0]


@pytest.mark.django_db
def test_ag_edit_readonly_is_stack_table():
    abfrage = _open_abfrage()
    client = Client()
    client.force_login(_user_in_group("stack_cluster", "gr.cluster"))
    with patch("app.views.abfragen.ldap_utils.get_ag_members", return_value=[]):
        html = client.get(f"/abfragen/{abfrage.pk}/ag/ag.kueche/").content.decode()
    assert "Nur Ansicht" in html
    assert "ca-stack-table" in html


@pytest.mark.django_db
@pytest.mark.parametrize("dates, error", [
    ({"date": "2024-09-01", "ends_at": "2024-08-31", "grace_ends_at": "2024-10-07"}, "nacheinander liegen"),
    ({"date": "2024-09-01", "ends_at": "2024-09-30", "grace_ends_at": "2024-09-29"}, "nacheinander liegen"),
    ({"date": "not-a-date", "ends_at": "2024-09-30", "grace_ends_at": "2024-10-07"}, "gültige Daten"),
])
def test_new_abfrage_rejects_bad_dates(dates, error):
    # Mirrors cartei_db's ag_abfrage_date_order CHECK: re-render, don't 500.
    from app.models import AGAbfrage
    client = Client()
    client.force_login(_user_in_group("clusteruser", "gr.cluster"))
    response = client.post("/abfragen/new/", {"label": "Bad", **dates})
    # 200, not 4xx: the AJAX form swap would discard a 4xx response and reload.
    assert response.status_code == 200
    assert error in response.content.decode()  # shown as a toast on the re-rendered page
    assert not AGAbfrage.objects.filter(label="Bad").exists()
    assert f'value="{dates["ends_at"]}"'.encode() in response.content  # entered values are kept


@pytest.mark.django_db
def test_ag_edit_ldap_down_shows_message_and_saved_results():
    # #187: an unreachable LDAP must not 500 the page; saved results stay editable.
    import ldap
    from app.models import AGAbfrageResult, Tenant
    abfrage = _open_abfrage()
    tenant = Tenant.objects.create(
        first_name="Lena", last_name="Down", email="ld@ca.de",
        intranet_username="ld_user", intranet_uuid=uuid.uuid4(),
    )
    AGAbfrageResult.objects.create(abfrage=abfrage, ag_name="ag.kueche", tenant=tenant, status="AKTIV")
    client = Client()
    client.force_login(_user_in_group("ld_user", "ag.kueche"))

    with patch("app.views.abfragen.ldap_utils.get_ag_members", side_effect=ldap.SERVER_DOWN({})):
        response = client.get(f"/abfragen/{abfrage.pk}/ag/ag.kueche/")
    assert response.status_code == 200
    body = response.content.decode()
    assert "Mitgliederliste ist gerade nicht abrufbar" in body
    assert "Lena Down" in body
    assert not response.context["can_manage"]


@pytest.mark.django_db
def test_ag_edit_ldap_down_post_still_saves_status():
    import ldap
    from app.models import AGAbfrageResult, Tenant
    abfrage = _open_abfrage()
    tenant = Tenant.objects.create(
        first_name="T", last_name="D", email="td@ca.de",
        intranet_username="td_user", intranet_uuid=uuid.uuid4(),
    )
    client = Client()
    client.force_login(_user_in_group("td_user", "ag.kueche"))

    with patch("app.views.abfragen.ldap_utils.get_ag_members", side_effect=ldap.SERVER_DOWN({})):
        response = client.post(f"/abfragen/{abfrage.pk}/ag/ag.kueche/", {f"status_{tenant.pk}": "AKTIV"})
    assert response.status_code == 302
    assert AGAbfrageResult.objects.get(abfrage=abfrage, tenant=tenant).status == "AKTIV"
