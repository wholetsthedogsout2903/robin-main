"""SP-1.7: sites an admin adds in the UI are stored in the database and are read-only for the agent. Opaque names and
example.com addresses only."""

import pytest
from fastapi.testclient import TestClient

from bta import db
from bta.accounts import credentials, sites
from bta.config import agent_and_role, custom_site_rows, site_profile_hash, site_profiles, users
from bta.web.app import app

FIELDS = dict(name="Acme Portal", base_url="https://portal.example.com/", login_url="https://portal.example.com/login",
              domains="auth.example.net", selector="", mfa_type="none", notes="Invoices are under Billing.")


def admin():
    return users()["admin"]


def login(client, user, password):
    client.cookies.clear()
    assert client.post("/login", data={"user_id": user, "password": password}, follow_redirects=False).status_code == 303


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_SP_1_7_an_added_site_is_usable_but_read_only_for_the_general_agent():
    row = sites.create(admin(), **FIELDS)
    assert row["id"] == "acme-portal" and row["version"] == 1
    p = site_profiles()["acme-portal"]
    assert p.custom and p.approved and p.changes_need_markers and p.manual_entry_allowed
    assert p.login_config.mode == "agent" and p.login_config.login_url == "https://portal.example.com/login"
    assert p.allowed_domains == ["portal.example.com", "auth.example.net"]  # its own address is always allowed
    _, role = agent_and_role()
    assert "acme-portal" in role.allowed_sites
    assert {"create_draft", "edit", "submit", "send", "delete"} <= role.forbidden_on("acme-portal")
    assert not p.irreversible_markers and not p.action_markers  # nothing names a control that may change anything
    _, other = agent_and_role("knowledge-1")  # a role without the flag doesn't get it
    assert "acme-portal" not in other.allowed_sites


def test_SP_1_7_a_public_site_has_no_sign_in():
    sites.create(admin(), **{**FIELDS, "login_url": ""})
    assert site_profiles()["acme-portal"].login_config is None


@pytest.mark.parametrize("field,value,why", [
    ("base_url", "http://localhost:8000/", "isn't a public"),
    ("base_url", "http://127.0.0.1:8000/admin", "private or local"),
    ("base_url", "http://169.254.169.254/latest/", "private or local"),
    ("base_url", "http://10.0.0.5/", "private or local"),
    ("base_url", "https://intranet/", "isn't a public"),
    ("base_url", "https://printer.local/", "isn't a public"),
    ("base_url", "ftp://portal.example.com/", "full address"),
    ("base_url", "https://user:pw@portal.example.com/", "username or password"),
    ("login_url", "https://evil.localhost/login", "isn't a public"),
    ("domains", "com", "isn't a public"),
    ("domains", "co.uk", "too broad"),
    ("domains", "*.example.net", "wildcard"),
    ("domains", "127.0.0.1", "private or local"),
    ("mfa_type", "sms", "none or totp"),
    ("name", "   ", "name"),
    ("name", "!!!", "letters or numbers"),
])
def test_SP_1_7_the_form_refuses_addresses_that_would_widen_the_agents_reach(field, value, why):
    with pytest.raises(sites.SiteError, match=why):
        sites.create(admin(), **{**FIELDS, field: value})
    assert custom_site_rows() == []


def test_SP_1_7_a_site_can_not_take_a_configured_sites_id_and_only_admins_change_sites():
    with pytest.raises(sites.SiteError, match="already a site called 'ledger'"):
        sites.create(admin(), **{**FIELDS, "name": "Ledger"})
    with pytest.raises(sites.SiteError, match="only admins"):
        sites.create(users()["alice"], **FIELDS)
    with pytest.raises(sites.SiteError, match="configured|config"):
        sites.update(admin(), "ledger", **FIELDS)
    with pytest.raises(sites.SiteError, match="config"):
        sites.delete(admin(), "ledger")


def test_SP_1_3_every_edit_is_a_new_version_with_a_new_hash_and_keeps_the_id():
    sites.create(admin(), **FIELDS)
    h1 = site_profile_hash("acme-portal")
    row = sites.update(admin(), "acme-portal", **{**FIELDS, "name": "Acme Portal 2", "notes": "changed"})
    assert row["id"] == "acme-portal" and row["version"] == 2 and site_profiles()["acme-portal"].name == "Acme Portal 2"
    assert site_profile_hash("acme-portal") != h1
    with pytest.raises(sites.SiteError, match="isn't a public"):
        sites.update(admin(), "acme-portal", **{**FIELDS, "base_url": "http://localhost/"})
    assert site_profiles()["acme-portal"].version == 2  # a refused edit changes nothing


def test_SP_1_7_removing_a_site_removes_its_stored_logins():
    sites.create(admin(), **FIELDS)
    agent, _ = agent_and_role()
    credentials.save(agent.id, "acme-portal", "fake-user", "fake-pass", None, "manual", "admin")
    assert credentials.ref(agent.id, "acme-portal")
    sites.delete(admin(), "acme-portal")
    assert "acme-portal" not in site_profiles() and credentials.ref(agent.id, "acme-portal") is None
    sites.create(admin(), **FIELDS)  # adding it again doesn't revive the old login
    assert credentials.ref(agent.id, "acme-portal") is None


def test_SP_1_7_the_web_flow_add_edit_remove_and_members_are_kept_out(client):
    login(client, "alice", "dev-alice")
    assert client.get("/admin/sites").status_code == 403
    assert client.post("/admin/sites", data={"name": "X", "base_url": "https://x.example.com/"}).status_code == 403
    login(client, "admin", "dev-admin")
    page = client.get("/admin/sites").text
    assert "Add a site" in page and "Built in" in page
    r = client.post("/admin/sites", data={"name": "Acme Portal", "base_url": "https://portal.example.com/",
                                          "login_url": "https://portal.example.com/login", "allowed_domains": "",
                                          "logged_in_selector": "", "mfa_type": "none", "notes": ""},
                    follow_redirects=False)
    assert r.status_code == 303 and "acme-portal" in site_profiles()
    assert "Acme Portal" in client.get("/admin/sites").text and "Edit acme-portal" in client.get("/admin/sites/acme-portal/edit").text
    bad = client.post("/admin/sites", data={"name": "Bad", "base_url": "http://127.0.0.1:8000/"})
    assert bad.status_code == 400 and "private or local" in bad.text and "bad" not in site_profiles()
    assert client.post("/admin/sites/acme-portal", data={"name": "Acme Portal", "base_url": "https://portal.example.com/",
                                                         "login_url": "https://portal.example.com/login", "notes": "n"}, follow_redirects=False).status_code == 303
    assert site_profiles()["acme-portal"].version == 2
    cred = client.get("/credentials").text  # it appears on Credentials with a sign-in link and a form
    assert 'href="https://portal.example.com/login"' in cred and 'action="/credentials/acme-portal"' in cred
    assert client.get("/").status_code == 200 and "Acme Portal" in client.get("/").text  # and on the new task page
    assert client.post("/admin/sites/acme-portal/delete", follow_redirects=False).status_code == 303
    assert "acme-portal" not in site_profiles()
    assert client.get("/admin/sites/ledger/edit").status_code == 404
