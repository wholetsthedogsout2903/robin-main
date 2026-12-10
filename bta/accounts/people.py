"""NF-1a to NF-1c: inviting people, signing in with Google, and deactivating people.

Admins invite by name, email and role; the invite is a one-time link the admin sends themselves (the app doesn't send
email, CV-1 P1). The invited person sets a password or continues with Google, which must confirm the invited email.
Managing an agent stays in config (Agent.manager_id). Only a token's hash is stored, never the token.
"""

import hashlib
import json
import re
import secrets
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from bta import db
from bta.config import ROOT, User, settings, users

INVITE_HOURS = 72
MIN_PASSWORD = 12
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"


class PeopleError(Exception):
    pass


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _email(value: str) -> str:
    email = value.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise PeopleError("that doesn't look like an email address")
    return email


def by_email(email: str) -> User | None:
    email = email.strip().lower()
    return next((u for u in users().values() if u.email and u.email.lower() == email), None)


def sign_up_open() -> bool:
    """NF-1d: sign-up is open only until the install has an admin."""
    return not any(u.role == "admin" for u in users().values())


def sign_up(customer_id: str, name: str, email: str, password: str) -> User:
    """NF-1d: the first person on a fresh install signs up and is its admin, with no invite. Everyone after them is
    invited by an admin (NF-1a). The check and the insert are one statement, so two sign-ups can't both win."""
    from bta.web.auth import hash_password
    if not sign_up_open():
        raise PeopleError("this install already has an admin: ask them to invite you")
    email = _email(email)
    if not name.strip():
        raise PeopleError("give your name")
    if len(password) < MIN_PASSWORD:
        raise PeopleError(f"use at least {MIN_PASSWORD} characters")
    if by_email(email) or db.one("SELECT id FROM people WHERE email = ? AND status != 'deactivated'", email):
        raise PeopleError(f"{email} already has an account")
    pid = db.new_id()
    db.execute("INSERT INTO people (id, customer_id, name, email, role, password_hash, status, invited_by, created_at, "
               "updated_at) SELECT ?, ?, ?, ?, 'admin', ?, 'active', '', ?, ? "
               "WHERE NOT EXISTS (SELECT 1 FROM people WHERE role = 'admin' AND status = 'active')",
               pid, customer_id, name.strip(), email, hash_password(password), db.now(), db.now())
    if db.one("SELECT id FROM people WHERE id = ?", pid) is None:
        raise PeopleError("this install already has an admin: ask them to invite you")
    return users()[pid]


def listing(customer_id: str) -> list[dict]:
    return db.query("SELECT * FROM people WHERE customer_id = ? ORDER BY created_at", customer_id)


def _new_link(person_id: str, admin: User) -> str:
    db.execute("UPDATE invites SET used_at = ? WHERE person_id = ? AND used_at IS NULL", db.now(), person_id)
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO invites (token_sha256, person_id, created_by, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
               _sha(token), person_id, admin.id, db.now(), db.now() + INVITE_HOURS * 3600)
    return token


def invite(customer_id: str, admin: User, name: str, email: str, role: str) -> tuple[dict, str]:
    """NF-1a: admins only. Returns the person and the one-time token for their link (shown once)."""
    if admin.role != "admin":
        raise PeopleError("only admins invite people")
    if role not in ("member", "admin"):
        raise PeopleError("role is member or admin")
    email = _email(email)
    if not name.strip():
        raise PeopleError("give the person's name")
    taken = by_email(email) or db.one("SELECT id FROM people WHERE email = ? AND status != 'deactivated'", email)
    if taken:
        raise PeopleError(f"{email} already has an account or an open invite")
    pid = db.new_id()
    db.execute("INSERT INTO people (id, customer_id, name, email, role, password_hash, status, invited_by, created_at, "
               "updated_at) VALUES (?, ?, ?, ?, ?, '', 'invited', ?, ?, ?)",
               pid, customer_id, name.strip(), email, role, admin.id, db.now(), db.now())
    return db.one("SELECT * FROM people WHERE id = ?", pid), _new_link(pid, admin)


def reinvite(person_id: str, admin: User) -> str:
    """A new link for someone who hasn't accepted; the old link stops working."""
    p = db.one("SELECT * FROM people WHERE id = ?", person_id)
    if admin.role != "admin" or p is None or p["status"] != "invited":
        raise PeopleError("only an open invite can get a new link")
    return _new_link(person_id, admin)


def open_invite(token: str) -> dict:
    """The person an unused, unexpired link is for."""
    inv = db.one("SELECT * FROM invites WHERE token_sha256 = ?", _sha(token or ""))
    if inv is None or inv["used_at"] is not None or inv["expires_at"] < db.now():
        raise PeopleError("this invite link has expired or was already used: ask your admin for a new one")
    p = db.one("SELECT * FROM people WHERE id = ?", inv["person_id"])
    if p is None or p["status"] != "invited":
        raise PeopleError("this invite is no longer open")
    return p


def _activate(person: dict, token: str, password_hash: str = "") -> User:
    db.execute("UPDATE people SET status = 'active', password_hash = ?, updated_at = ? WHERE id = ?",
               password_hash, db.now(), person["id"])
    db.execute("UPDATE invites SET used_at = ? WHERE token_sha256 = ?", db.now(), _sha(token))
    return users()[person["id"]]


def accept_with_password(token: str, password: str) -> User:
    from bta.web.auth import hash_password
    person = open_invite(token)
    if len(password) < MIN_PASSWORD:
        raise PeopleError(f"use at least {MIN_PASSWORD} characters")
    return _activate(person, token, hash_password(password))


def deactivate(person_id: str, admin: User) -> None:
    """NF-1c: signs them out everywhere at once (a session names a user who no longer exists)."""
    if admin.role != "admin":
        raise PeopleError("only admins deactivate people")
    if person_id == admin.id:
        raise PeopleError("you can't deactivate yourself")
    p = db.one("SELECT * FROM people WHERE id = ?", person_id)
    if p is None:
        raise PeopleError("people from config/users.yaml are removed there")
    db.execute("UPDATE people SET status = 'deactivated', updated_at = ? WHERE id = ?", db.now(), person_id)
    db.execute("UPDATE invites SET used_at = ? WHERE person_id = ? AND used_at IS NULL", db.now(), person_id)
    db.execute("DELETE FROM google_sign_in WHERE user_id = ?", person_id)


# --- Google sign-in (NF-1b) ------------------------------------------------------------------------------------

def google_client() -> dict | None:
    """A Web application OAuth client from Google Cloud: one saved for sign-in in the data folder, or else the client
    that connects Google accounts, since one client serves both once both callbacks are registered on it. None turns
    the button off."""
    connect = settings().google_oauth.get("client_file")
    for path in (Path(settings().data_path) / "google_sign_in_client.json", ROOT / connect if connect else None):
        if path and path.is_file():
            return json.loads(path.read_text()).get("web") or None
    return None


def google_origin() -> str:
    """Where Google sends people back: the app's address as registered on the OAuth client (the origin of the
    connect callback in settings). Empty when none is set; then the address the person used is sent."""
    u = urlsplit(settings().google_oauth.get("redirect_uri", ""))
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else ""


def google_auth_url(state: str, redirect_uri: str) -> str:
    c = google_client()
    return GOOGLE_AUTH + "?" + urlencode({"client_id": c["client_id"], "redirect_uri": redirect_uri,
                                          "response_type": "code", "scope": "openid email profile", "state": state,
                                          "prompt": "select_account"})


def google_identity(code: str, redirect_uri: str) -> dict:
    """Exchanges the code and verifies Google's signed ID token. Returns its claims."""
    import requests
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token
    c = google_client()
    r = requests.post(GOOGLE_TOKEN, data={"code": code, "client_id": c["client_id"], "client_secret": c["client_secret"],
                                          "redirect_uri": redirect_uri, "grant_type": "authorization_code"}, timeout=20)
    if not r.ok:
        raise PeopleError("Google didn't accept the sign-in; try again")
    return id_token.verify_oauth2_token(r.json()["id_token"], google_requests.Request(), c["client_id"])


def sign_in_with_google(claims: dict, invite_token: str | None = None) -> User:
    """NF-1b: Google must have verified the email. An invite binds the account if the email is the invited one;
    otherwise the person is found by their linked Google account, or by the email on their account (first time)."""
    if not claims.get("email_verified"):
        raise PeopleError("Google hasn't verified that email address")
    sub, email = claims["sub"], claims["email"].lower()
    if invite_token:
        person = open_invite(invite_token)
        if person["email"] != email:
            raise PeopleError(f"this invite is for {person['email']}; you signed in to Google as {email}")
        user = _activate(person, invite_token)
    else:
        linked = db.one("SELECT user_id FROM google_sign_in WHERE google_sub = ?", sub)
        user = users().get(linked["user_id"]) if linked else by_email(email)
        if user is None:
            raise PeopleError(f"no account for {email}: ask your admin for an invite")
    other = db.one("SELECT user_id FROM google_sign_in WHERE google_sub = ?", sub)
    if other and other["user_id"] != user.id:
        raise PeopleError("that Google account is linked to someone else")
    db.execute("INSERT OR REPLACE INTO google_sign_in (user_id, google_sub, email, linked_at) VALUES (?, ?, ?, ?)",
               user.id, sub, email, db.now())
    return user
