"""SP-1.9: sites an admin adds, edits and removes in the UI.

An added site lives in the database (`custom_sites`) and is read-only for the agent: sign-in uses the agent mode, every
change needs a site marker and none are defined, and the role forbids every changing action there (bta.config). A site
that config defines can be edited and removed too: the row is an override on top of config (only the fields the form
shows), and a removal is a marker on that row, so it can be undone and config is never rewritten. Terms review is
skipped for now (decision 2026-11-29).

The domain guardrail (GA-3.1) allows a domain and all its subdomains, so a domain that is too broad, or an address
that is on this machine or its private network, would let the agent's browser reach what it must not. Those are
refused here, because the form is the only place a site's domains are set. Addresses that config already uses are
kept as they are: the sandbox sites live on .localhost.
"""

import ipaddress
import re
from urllib.parse import urlparse

from bta import db
from bta.accounts import credentials
from bta import config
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


def _host(host: str, what: str, trusted: frozenset = frozenset()) -> str:
    host = (host or "").strip().lower().rstrip(".")
    if not host:
        raise SiteError(f"{what}: give an address")
    if host in trusted:
        return host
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


def _url(value: str, what: str, trusted: frozenset = frozenset()) -> str:
    u = urlparse((value or "").strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise SiteError(f"{what}: use a full address starting with https://")
    if u.username or u.password:
        raise SiteError(f"{what}: leave a username or password out of the address")
    _host(u.hostname, what, trusted)
    return u.geturl()


def _domain(value: str, trusted: frozenset = frozenset()) -> str:
    value = value.strip()
    if "*" in value:
        raise SiteError(f"{value}: a domain can't have a wildcard; its subdomains are included")
    host = _host(urlparse(value).hostname if "//" in value else value, "Allowed domains", trusted)
    if host.count(".") == 1 and host in _SHARED_SUFFIXES:
        raise SiteError(f"{host} is too broad: add the site's own domain")
    return host


def slug(name: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    if not out:
        raise SiteError("give the site a name with letters or numbers")
    return out


def _clean(name: str, base_url: str, login_url: str, domains: str, selector: str, mfa_type: str, notes: str,
           trusted: frozenset = frozenset()) -> dict:
    name = name.strip()
    if not name or len(name) > 80:
        raise SiteError("give the site a name of up to 80 characters")
    base_url = _url(base_url, "Website address", trusted)
    login_url = _url(login_url, "Sign-in page", trusted) if login_url.strip() else ""
    hosts = [urlparse(base_url).hostname.lower()] + ([urlparse(login_url).hostname.lower()] if login_url else [])
    listed = [_domain(d, trusted) for d in re.split(r"[,\s]+", domains) if d.strip()]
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


def _config_hosts(site_id: str) -> frozenset:
    """The addresses config itself gives a site: trusted, so editing a built-in site never trips over them."""
    p = config._file_site_profiles().get(site_id)
    if p is None:
        return frozenset()
    urls = [p.base_url] + ([p.login_config.login_url] if p.login_config else [])
    return frozenset({urlparse(u).hostname.lower() for u in urls if urlparse(u).hostname} | set(p.allowed_domains))


def is_builtin(site_id: str) -> bool:
    return site_id in config._file_site_profiles()


def get(site_id: str) -> dict | None:
    return db.one("SELECT * FROM custom_sites WHERE id = ?", site_id)


def form_values(site_id: str) -> dict | None:
    """What the edit form starts with: the site as it is now, whether config or the UI defines it."""
    p = site_profiles().get(site_id)
    if p is None:
        return None
    lc = p.login_config
    return {"name": p.name, "base_url": p.base_url, "login_url": lc.login_url if lc else "",
            "domains": ", ".join(p.allowed_domains), "selector": lc.logged_in_selector if lc else "",
            "mfa_type": lc.mfa_type if lc and lc.mfa_type in ("none", "totp") else "none", "notes": p.notes}


def removed_builtins() -> list[str]:
    return [r["id"] for r in db.query("SELECT id FROM custom_sites WHERE removed = 1") if is_builtin(r["id"])]


def _free_id(name: str) -> tuple[str, str]:
    """The same site can be added again, for another login: a name that's taken becomes "Name 2", "Name 3"..."""
    taken = set(site_profiles()) | {r["id"] for r in db.query("SELECT id FROM custom_sites")} | set(
        config._file_site_profiles())
    base, n = slug(name), 1
    while True:
        site_id = base if n == 1 else f"{base[:36]}-{n}"
        if site_id not in taken:
            return site_id, name if n == 1 else f"{name} {n}"
        n += 1


def create(user: User, **fields) -> dict:
    _admin(user)
    clean = _clean(**fields)
    site_id, clean["name"] = _free_id(clean["name"])
    db.execute("INSERT INTO custom_sites (id, name, base_url, login_url, allowed_domains, logged_in_selector, mfa_type, "
               "notes, version, created_by, created_at, updated_by, updated_at, removed) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 0)",
               site_id, clean["name"], clean["base_url"], clean["login_url"], clean["allowed_domains"],
               clean["logged_in_selector"], clean["mfa_type"], clean["notes"], user.id, db.now(), user.id, db.now())
    return get(site_id)


def update(user: User, site_id: str, **fields) -> dict:
    """SP-1.3: every change is a new version, which each run records. A site config defines gets an override row."""
    _admin(user)
    if site_id not in site_profiles():
        raise SiteError("there's no such site")
    clean = _clean(**fields, trusted=_config_hosts(site_id))
    old = get(site_id)
    if old is None:  # first edit of a site config defines
        db.execute("INSERT INTO custom_sites (id, name, base_url, login_url, allowed_domains, logged_in_selector, "
                   "mfa_type, notes, version, created_by, created_at, updated_by, updated_at, removed) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 0)",
                   site_id, clean["name"], clean["base_url"], clean["login_url"], clean["allowed_domains"],
                   clean["logged_in_selector"], clean["mfa_type"], clean["notes"], user.id, db.now(), user.id, db.now())
    else:
        db.execute("UPDATE custom_sites SET name = ?, base_url = ?, login_url = ?, allowed_domains = ?, "
                   "logged_in_selector = ?, mfa_type = ?, notes = ?, version = ?, updated_by = ?, updated_at = ?, "
                   "removed = 0 WHERE id = ?",
                   clean["name"], clean["base_url"], clean["login_url"], clean["allowed_domains"],
                   clean["logged_in_selector"], clean["mfa_type"], clean["notes"], (old["version"] or 0) + 1, user.id,
                   db.now(), site_id)
    return get(site_id)


def delete(user: User, site_id: str) -> None:
    """Removing a site also removes the logins stored for it, so adding it again never revives them. A site config
    defines is only marked removed, so it can be restored."""
    _admin(user)
    if site_id not in site_profiles():
        raise SiteError("there's no such site")
    if db.query("SELECT id FROM runs WHERE status IN ('queued', 'running', 'waiting_for_answer') "
                "AND (prompt LIKE ? OR plan LIKE ?)", f"%{site_id}%", f'%"{site_id}"%'):
        raise SiteError("a task that uses this site is still running: stop it first")
    for agent, _ in agents().values():
        for label in credentials.accounts(agent.id, site_id) or [""]:
            key = credentials.key(site_id, label)
            if credentials.ref(agent.id, key):
                credentials.delete(agent.id, key, user.id)
    if is_builtin(site_id):
        if get(site_id) is None:
            db.execute("INSERT INTO custom_sites (id, version, created_by, created_at, updated_by, updated_at, removed) "
                       "VALUES (?, 0, ?, ?, ?, ?, 1)", site_id, user.id, db.now(), user.id, db.now())
        else:
            db.execute("UPDATE custom_sites SET removed = 1, updated_by = ?, updated_at = ? WHERE id = ?",
                       user.id, db.now(), site_id)
    else:
        db.execute("DELETE FROM custom_sites WHERE id = ?", site_id)


def restore(user: User, site_id: str) -> None:
    """Undo the removal of a site config defines. Its stored logins were deleted with it and are entered again."""
    _admin(user)
    if site_id not in removed_builtins():
        raise SiteError("that site wasn't removed")
    db.execute("UPDATE custom_sites SET removed = 0, updated_by = ?, updated_at = ? WHERE id = ?",
               user.id, db.now(), site_id)
