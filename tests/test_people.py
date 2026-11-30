"""NF-1a to NF-1c: inviting people, Google sign-in, deactivating. Opaque names and example.com addresses only."""

import re

import pytest
from fastapi.testclient import TestClient

from bta import db
from bta.accounts import people
from bta.config import users
from bta.web import app as web

CUSTOMER = "default"


def admin():
    return users()["admin"]


def _link_token(html: str) -> str:
    return re.search(r"/invite/([A-Za-z0-9_-]+)", html).group(1)


def test_NF_1a_only_admins_invite_and_the_link_works_once():
    with pytest.raises(people.PeopleError, match="only admins"):
        people.invite(CUSTOMER, users()["alice"], "P", "p@example.com", "member")
    person, token = people.invite(CUSTOMER, admin(), "P", "P@Example.com", "member")
    assert person["email"] == "p@example.com" and person["status"] == "invited"
    assert person["id"] not in users()  # can't sign in until accepted
    assert not db.one("SELECT * FROM invites WHERE token_sha256 = ?", token)  # only the hash is stored
    with pytest.raises(people.PeopleError, match="at least"):
        people.accept_with_password(token, "short")
    user = people.accept_with_password(token, "a-long-enough-password")
    assert user.role == "member" and users()[person["id"]].source == "invited"
    with pytest.raises(people.PeopleError, match="expired or was already used"):
        people.accept_with_password(token, "a-long-enough-password")


def test_NF_1a_an_email_is_invited_once_and_a_new_link_replaces_the_old():
    person, old = people.invite(CUSTOMER, admin(), "P", "p@example.com", "member")
    with pytest.raises(people.PeopleError, match="already has"):
        people.invite(CUSTOMER, admin(), "Q", "p@example.com", "member")
    new = people.reinvite(person["id"], admin())
    with pytest.raises(people.PeopleError):
        people.open_invite(old)
    assert people.open_invite(new)["id"] == person["id"]


def test_NF_1a_an_expired_link_is_refused():
    _, token = people.invite(CUSTOMER, admin(), "P", "p@example.com", "member")
    db.execute("UPDATE invites SET expires_at = ?", db.now() - 1)
    with pytest.raises(people.PeopleError, match="expired"):
        people.open_invite(token)


def test_NF_1a_NF_1c_the_whole_flow_on_the_web_and_deactivation_signs_out(monkeypatch):
    client = TestClient(web.app)
    real_current_user = web.current_user
    monkeypatch.setattr(web, "current_user", lambda request: users()["alice"])
    assert client.post("/admin/people/invite", data={"name": "P", "email": "p@example.com"},
                       follow_redirects=False).status_code == 403  # members can't invite
    monkeypatch.setattr(web, "current_user", lambda request: admin())
    token = _link_token(client.post("/admin/people/invite", data={"name": "P", "email": "p@example.com",
                                                                   "role": "member"}).text)
    monkeypatch.setattr(web, "current_user", real_current_user)

    guest = TestClient(web.app)
    assert "p@example.com" in guest.get(f"/invite/{token}").text
    r = guest.post(f"/invite/{token}", data={"password": "a-long-enough-password",
                                             "confirm": "a-long-enough-password"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert guest.get("/", follow_redirects=False).status_code == 200  # signed in
    assert TestClient(web.app).post("/login", data={"user_id": "P@example.com", "password": "a-long-enough-password"},
                                    follow_redirects=False).headers["location"] == "/"  # by email too

    pid = db.one("SELECT id FROM people")["id"]
    with pytest.raises(people.PeopleError, match="yourself"):
        people.deactivate("admin", admin())
    people.deactivate(pid, admin())
    assert guest.get("/", follow_redirects=False).headers["location"] == "/login"  # the old session is dead
    assert TestClient(web.app).post("/login", data={"user_id": "p@example.com", "password": "a-long-enough-password"},
                                    follow_redirects=False).headers["location"] == "/login?error=1"


def claims(email="p@example.com", sub="g-1", verified=True):
    return {"sub": sub, "email": email, "email_verified": verified}


def test_NF_1b_google_sign_in_needs_the_invited_verified_email():
    _, token = people.invite(CUSTOMER, admin(), "P", "p@example.com", "admin")
    with pytest.raises(people.PeopleError, match="verified"):
        people.sign_in_with_google(claims(verified=False), token)
    with pytest.raises(people.PeopleError, match="this invite is for"):
        people.sign_in_with_google(claims(email="other@example.com"), token)
    user = people.sign_in_with_google(claims(), token)
    assert user.role == "admin" and not user.password_hash  # Google only: no password to guess
    assert people.sign_in_with_google(claims()).id == user.id  # next time, by the linked Google account
    with pytest.raises(people.PeopleError, match="no account"):
        people.sign_in_with_google(claims(email="stranger@example.com", sub="g-2"))


def test_NF_1b_a_config_user_with_an_email_signs_in_with_google(isolated):
    import yaml
    from bta import config
    raw = yaml.safe_load((isolated / "users.yaml").read_text())
    raw["users"][0]["email"] = "first@example.com"
    (isolated / "users.yaml").write_text(yaml.safe_dump(raw))
    config.config_users.cache_clear()
    assert people.sign_in_with_google(claims(email="first@example.com", sub="g-9")).id == raw["users"][0]["id"]


def test_NF_1b_the_callback_checks_its_state(monkeypatch):
    monkeypatch.setattr(people, "google_client", lambda: {"client_id": "id", "client_secret": "s"})
    monkeypatch.setattr(people, "google_identity", lambda code, uri: claims())
    _, token = people.invite(CUSTOMER, admin(), "P", "p@example.com", "member")
    client = TestClient(web.app)
    start = client.get(f"/auth/google?invite={token}", follow_redirects=False)
    state = re.search(r"state=([^&]+)", start.headers["location"]).group(1)
    bad = client.get("/auth/google/callback?code=c&state=forged", follow_redirects=False)
    assert bad.headers["location"].startswith("/login?message=")
    good = client.get(f"/auth/google/callback?code=c&state={state}", follow_redirects=False)
    assert good.headers["location"] == "/" and client.get("/", follow_redirects=False).status_code == 200


def test_NF_1a_the_admin_screen_lists_people(monkeypatch):
    people.invite(CUSTOMER, admin(), "Pending Person", "p@example.com", "member")
    monkeypatch.setattr(web, "current_user", lambda request: admin())
    page = TestClient(web.app).get("/admin").text
    assert "Pending Person" in page and "New link" in page and "in config/users.yaml" in page


def test_NF_1d_the_first_sign_up_is_the_admin_and_then_sign_up_closes(isolated):
    import yaml
    from bta import config
    raw = yaml.safe_load((isolated / "users.yaml").read_text())
    raw["users"] = [u for u in raw["users"] if u["role"] != "admin"]  # a fresh install: no admin yet
    (isolated / "users.yaml").write_text(yaml.safe_dump(raw))
    config.config_users.cache_clear()
    assert people.sign_up_open()
    client = TestClient(web.app)
    assert client.get("/signup").status_code == 200 and "Sign up" in client.get("/login").text
    with pytest.raises(people.PeopleError, match="at least"):
        people.sign_up(CUSTOMER, "O", "o@example.com", "short")
    r = client.post("/signup", data={"name": "O", "email": "O@Example.com", "password": "a-long-enough-password",
                                     "confirm": "a-long-enough-password"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/" and "bta_session" in r.cookies
    owner = people.by_email("o@example.com")
    assert owner.role == "admin" and owner.password_hash and not people.sign_up_open()
    assert client.get("/signup").status_code == 410 and "Sign up" not in client.get("/login").text
    with pytest.raises(people.PeopleError, match="already has an admin"):
        people.sign_up(CUSTOMER, "P", "p@example.com", "a-long-enough-password")
    _, token = people.invite(CUSTOMER, owner, "M", "m@example.com", "member")  # the new admin invites people
    assert people.accept_with_password(token, "a-long-enough-password").role == "member"
