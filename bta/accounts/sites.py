"""SP-1.7: sites an admin adds, edits and removes in the UI.

They live in the database (`custom_sites`), not in config/sites, and are read-only for the agent: sign-in uses the
agent mode, every change needs a site marker and none are defined, and the role forbids every changing action there
(bta.config). Terms review is skipped for now (decision 2026-11-29).

The domain guardrail (GA-3.1) allows a domain and all its subdomains, so a domain that is too broad, or an address
that is on this machine or its private network, would let the agent's browser reach what it must not. Those are
refused here, because the form is the only place a site's domains are set.
"""

import ipaddress
import re
from urllib.parse import urlparse

from bta import db
from bta.accounts import credentials
from bta.config import User, agents, site_profiles

SIGNED_IN_DEFAULT = "a[href*='logout'], a[href*='sign_out'], a[href*='signout']"
MAX_DOMAINS = 20
_HOST = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+")
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet", ".corp")
# Two-label suffixes: a site on one of these needs its own name in front, or "co.uk" would allow every UK company.
_SHARED_SUFFIXES = {"co.uk", "org.uk", "gov.uk", "ac.uk", "com.au", "net.au", "org.au", "co.nz", "co.jp", "com.br",
                    "co.in", "co.za", "com.mx", "com.sg"}


class SiteError(Exception):
    pass


def _host(host: str, what: str) -> str:
    host = (host or "").strip().lower().rstrip(".")
    if not host:
        raise SiteError(f"{what}: give an address")
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global:
            raise SiteError(f"{what}: {host} is a private or local address")
        return host
    if host == "localhost" or host.endswith(_LOCAL_SUFFIXES) or not _HOST.fullmatch(host) or host.rsplit(".", 1)[1].isdigit():
        raise SiteError(f"{what}: {host} isn't a public website address")
    return host


def _url(value: str, what: str) -> str:
    u = urlparse((value or "").strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise SiteError(f"{what}: use a full address starting with https://")
    if u.username or u.password:
        raise SiteError(f"{what}: leave a username or password out of the address")
    _host(u.hostname, what)
    return u.geturl()


def _domain(value: str) -> str:
    value = value.strip()
    if "*" in value:
        raise SiteError(f"{value}: a domain can't have a wildcard; its subdomains are included")
    host = _host(urlparse(value).hostname if "//" in value else value, "Allowed domains")
    if host.count(".") == 1 and host in _SHARED_SUFFIXES:
        raise SiteError(f"{host} is too broad: add the site's own domain")
    return host


def slug(name: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    if not out:
        raise SiteError("give the site a name with letters or numbers")
    return out


def _clean(name: str, base_url: str, login_url: str, domains: str, selector: str, mfa_type: str, notes: str) -> dict:
    name = name.strip()
    if not name or len(name) > 80:
        raise SiteError("give the site a name of up to 80 characters")
    base_url = _url(base_url, "Website address")
    login_url = _url(login_url, "Sign-in page") if login_url.strip() else ""
    hosts = [urlparse(base_url).hostname.lower()] + ([urlparse(login_url).hostname.lower()] if login_url else [])
    listed = [_domain(d) for d in re.split(r"[,\s]+", domains) if d.strip()]
    allowed = list(dict.fromkeys(hosts + listed))  # the site's own addresses are always allowed
    if len(allowed) > MAX_DOMAINS:
        raise SiteError(f"at most {MAX_DOMAINS} domains")
    if mfa_type not in ("none", "totp"):
        raise SiteError("the sign-in code type is none or totp")
    selector = (selector or "").strip() or SIGNED_IN_DEFAULT
    if len(selector) > 300 or "\n" in selector:
        raise SiteError("the signed-in marker is one short CSS selector")
    if len(notes) > 2000:
        raise SiteError("notes are up to 2000 characters")
    return {"name": name, "base_url": base_url, "login_url": login_url, "allowed_domains": allowed,
            "logged_in_selector": selector, "mfa_type": mfa_type, "notes": notes.strip()}


def _admin(user: User) -> None:
    if user.role != "admin":
        raise SiteError("only admins add or change sites")


def create(user: User, **fields) -> dict:
    _admin(user)
    clean = _clean(**fields)
    site_id = slug(clean["name"])
    if site_id in site_profiles():
        raise SiteError(f"there's already a site called '{site_id}'")
    db.execute("INSERT INTO custom_sites (id, name, base_url, login_url, allowed_domains, logged_in_selector, mfa_type, "
               "notes, version, created_by, created_at, updated_by, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
               site_id, clean["name"], clean["base_url"], clean["login_url"], clean["allowed_domains"],
               clean["logged_in_selector"], clean["mfa_type"], clean["notes"], user.id, db.now(), user.id, db.now())
    return get(site_id)


def get(site_id: str) -> dict | None:
    return db.one("SELECT * FROM custom_sites WHERE id = ?", site_id)


def update(user: User, site_id: str, **fields) -> dict:
    """SP-1.3: every change is a new version, which each run records."""
    _admin(user)
    old = get(site_id)
    if old is None:
        raise SiteError("that site was added in config and can't be changed here")
    clean = _clean(**fields)
    db.execute("UPDATE custom_sites SET name = ?, base_url = ?, login_url = ?, allowed_domains = ?, "
               "logged_in_selector = ?, mfa_type = ?, notes = ?, version = ?, updated_by = ?, updated_at = ? WHERE id = ?",
               clean["name"], clean["base_url"], clean["login_url"], clean["allowed_domains"],
               clean["logged_in_selector"], clean["mfa_type"], clean["notes"], old["version"] + 1, user.id, db.now(), site_id)
    return get(site_id)


def delete(user: User, site_id: str) -> None:
    """Removing a site also removes the logins stored for it, so adding it again never revives them."""
    _admin(user)
    if get(site_id) is None:
        raise SiteError("that site was added in config and can't be removed here")
    if db.query("SELECT id FROM runs WHERE status IN ('queued', 'running', 'waiting_for_answer') "
                "AND (prompt LIKE ? OR plan LIKE ?)", f"%{site_id}%", f'%"{site_id}"%'):
        raise SiteError("a task that uses this site is still running: stop it first")
    for agent, _ in agents().values():
        for label in credentials.accounts(agent.id, site_id) or [""]:
            key = credentials.key(site_id, label)
            if credentials.ref(agent.id, key):
                credentials.delete(agent.id, key, user.id)
    db.execute("DELETE FROM custom_sites WHERE id = ?", site_id)
