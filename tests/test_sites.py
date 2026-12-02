"""SP-1.9: sites an admin adds in the UI are stored in the database and are read-only for the agent. Opaque names and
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


def test_SP_1_9_an_added_site_is_usable_but_read_only_for_the_general_agent():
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


def test_SP_1_9_a_public_site_has_no_sign_in():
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
def test_SP_1_9_the_form_refuses_addresses_that_would_widen_the_agents_reach(field, value, why):
    with pytest.raises(sites.SiteError, match=why):
        sites.create(admin(), **{**FIELDS, field: value})
    assert custom_site_rows() == []


def test_SP_1_9_only_admins_change_sites():
    for call in (lambda u: sites.create(u, **FIELDS), lambda u: sites.update(u, "ledger", **FIELDS),
                 lambda u: sites.delete(u, "ledger"), lambda u: sites.restore(u, "ledger")):
        with pytest.raises(sites.SiteError, match="only admins"):
            call(users()["alice"])
    with pytest.raises(sites.SiteError, match="no such site"):
        sites.update(admin(), "nope", **FIELDS)


def test_SP_1_3_every_edit_is_a_new_version_with_a_new_hash_and_keeps_the_id():
    sites.create(admin(), **FIELDS)
    h1 = site_profile_hash("acme-portal")
    row = sites.update(admin(), "acme-portal", **{**FIELDS, "name": "Acme Portal 2", "notes": "changed"})
    assert row["id"] == "acme-portal" and row["version"] == 2 and site_profiles()["acme-portal"].name == "Acme Portal 2"
    assert site_profile_hash("acme-portal") != h1
    with pytest.raises(sites.SiteError, match="isn't a public"):
        sites.update(admin(), "acme-portal", **{**FIELDS, "base_url": "http://localhost/"})
    assert site_profiles()["acme-portal"].version == 2  # a refused edit changes nothing


def test_SP_1_9_removing_a_site_removes_its_stored_logins():
    sites.create(admin(), **FIELDS)
    agent, _ = agent_and_role()
    credentials.save(agent.id, "acme-portal", "fake-user", "fake-pass", None, "manual", "admin")
    assert credentials.ref(agent.id, "acme-portal")
    sites.delete(admin(), "acme-portal")
    assert "acme-portal" not in site_profiles() and credentials.ref(agent.id, "acme-portal") is None
    sites.create(admin(), **FIELDS)  # adding it again doesn't revive the old login
    assert credentials.ref(agent.id, "acme-portal") is None


def test_SP_1_9_the_web_flow_add_edit_remove_and_members_are_kept_out(client):
    login(client, "alice", "dev-alice")
    assert client.get("/admin/sites").status_code == 403
    assert client.post("/admin/sites", data={"name": "X", "base_url": "https://x.example.com/"}).status_code == 403
    login(client, "admin", "dev-admin")
    page = client.get("/admin/sites").text
    assert "Add a site" in page and "config" in page and "Edit" in page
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
    assert client.get("/admin/sites/nope/edit").status_code == 404
    assert "Edit ledger" in client.get("/admin/sites/ledger/edit").text  # a site from config is editable too


def _ledger_fields(**over):
    f = sites.form_values("ledger")
    return {"name": f["name"], "base_url": f["base_url"], "login_url": f["login_url"], "domains": f["domains"],
            "selector": f["selector"], "mfa_type": f["mfa_type"], "notes": f["notes"], **over}


def test_SP_1_9_editing_a_site_from_config_overrides_only_what_the_form_shows():
    before = site_profiles()["ledger"]
    h1 = site_profile_hash("ledger")
    sites.update(admin(), "ledger", **_ledger_fields(name="Ledger (books)", notes="Ask for the statements page."))
    after = site_profiles()["ledger"]
    assert after.name == "Ledger (books)" and after.notes == "Ask for the statements page."
    assert after.version == before.version + 1 and site_profile_hash("ledger") != h1  # SP-1.3
    assert after.login_config.username_selector == before.login_config.username_selector  # selectors stay as config
    assert after.login_config.totp_selector == before.login_config.totp_selector and after.verification == before.verification
    assert after.irreversible_markers == before.irreversible_markers and not after.custom
    sites.update(admin(), "ledger", **_ledger_fields(name="Ledger (books)"))
    assert site_profiles()["ledger"].version == before.version + 2


def test_SP_1_9_a_site_from_config_can_change_its_sign_in_page_but_the_form_still_refuses_new_private_addresses():
    sites.update(admin(), "ledger", **_ledger_fields(login_url=""))  # the sandbox's .localhost addresses are config's own
    assert site_profiles()["ledger"].login_config is None
    with pytest.raises(sites.SiteError, match="private or local"):
        sites.update(admin(), "ledger", **_ledger_fields(domains="127.0.0.1"))
    with pytest.raises(sites.SiteError, match="isn't a public"):
        sites.update(admin(), "ledger", **_ledger_fields(login_url="http://other.localhost/login"))


def test_SP_1_9_removing_a_site_from_config_hides_it_everywhere_and_restore_brings_it_back_as_it_was():
    agent, role = agent_and_role()
    credentials.save(agent.id, "ledger", "fake-user", "fake-pass", None, "store", "admin")
    original = site_profiles()["ledger"]
    sites.delete(admin(), "ledger")
    assert "ledger" not in site_profiles() and "ledger" not in agent_and_role()[1].allowed_sites
    assert credentials.ref(agent.id, "ledger") is None  # its login went with it
    assert sites.removed_builtins() == ["ledger"]
    assert sites.create(admin(), **{**FIELDS, "name": "Ledger"})["id"] == "ledger-2"  # not the removed site's id
    sites.restore(admin(), "ledger")
    assert site_profiles()["ledger"] == original and "ledger" in agent_and_role()[1].allowed_sites
    assert credentials.ref(agent.id, "ledger") is None  # the login is entered again
    with pytest.raises(sites.SiteError, match="wasn't removed"):
        sites.restore(admin(), "ledger")


def test_CR_1_2_an_admin_can_replace_or_delete_any_stored_login_and_a_member_cannot(client):
    agent, _ = agent_and_role()
    credentials.save(agent.id, "billing", "fake-user", "fake-pass", None, "store", "admin")  # stored from the CLI
    login(client, "alice", "dev-alice")
    page = client.get("/credentials").text
    assert "Managed by an admin" in page and "Site settings" not in page and "Add a site" not in page
    assert client.post("/credentials/billing", data={"username": "u", "password": "p"}).status_code == 403
    assert client.post("/credentials/billing/delete").status_code == 403
    login(client, "admin", "dev-admin")
    page = client.get("/credentials").text
    assert "Managed by an admin" not in page and "Site settings" in page and "Add a site" in page
    for site in site_profiles().values():
        if site.login_config is not None:
            assert f'action="/credentials/{site.id}"' in page and f'href="/admin/sites/{site.id}/edit"' in page
    assert client.post("/credentials/billing", data={"username": "new-user", "password": "new-pass"},
                       follow_redirects=False).status_code == 303
    assert credentials.ref(agent.id, "billing")["source"] == "manual"
    assert client.post("/credentials/billing/delete", follow_redirects=False).status_code == 303
    assert credentials.ref(agent.id, "billing") is None


def test_SP_1_9_the_same_site_can_be_added_again_for_another_login():
    a = sites.create(admin(), **FIELDS)
    b = sites.create(admin(), **FIELDS)
    c = sites.create(admin(), **{**FIELDS, "name": "Ledger"})  # a built-in's name too
    assert (a["id"], b["id"], c["id"]) == ("acme-portal", "acme-portal-2", "ledger-2")
    assert (a["name"], b["name"], c["name"]) == ("Acme Portal", "Acme Portal 2", "Ledger 2")
    agent, _ = agent_and_role()
    credentials.save(agent.id, "acme-portal", "user-a", "pass-a", None, "manual", "admin")
    credentials.save(agent.id, "acme-portal-2", "user-b", "pass-b", None, "manual", "admin")
    assert credentials.fetch(agent.id, "acme-portal", "r1").username == "user-a"  # each copy has its own login
    assert credentials.fetch(agent.id, "acme-portal-2", "r1").username == "user-b"
    sites.delete(admin(), "acme-portal")  # removing one leaves the other, and its login
    assert "acme-portal-2" in site_profiles() and credentials.ref(agent.id, "acme-portal-2")
    assert credentials.ref(agent.id, "acme-portal") is None
    assert all(site_profiles()[i].custom and agent_and_role()[1].forbidden_on(i) for i in ("acme-portal-2", "ledger-2"))


def test_SP_1_9_copy_starts_the_add_form_with_the_sites_settings(client):
    login(client, "admin", "dev-admin")
    page = client.get("/admin/sites?copy=ledger").text
    assert "Add a site" in page and 'value="Ledger"' in page and "ledger.localhost" in page
    assert client.get("/admin/sites?copy=nope").status_code == 200  # an unknown site is just an empty form
    assert "?copy=ledger" in client.get("/credentials").text
