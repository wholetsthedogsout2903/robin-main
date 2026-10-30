"""Credential service (CR-1, CR-2). The only module that reads or writes secret values.

TODO(OQ-2): the secrets store is undecided. Until it is, the single backend is a local file encrypted with
Fernet (CR-2.6). Its key comes from BTA_SECRETS_KEY, or from data/secrets.key (mode 0600) if that is unset.
Callers only ever see a CredentialRef row, never the secret path's contents.
"""

import json
import os
import stat
from dataclasses import dataclass

import pyotp
from cryptography.fernet import Fernet

from bta import db
from bta.config import settings


class CredentialError(Exception):
    pass


@dataclass
class Credentials:
    username: str
    password: str
    totp_secret: str | None

    def clear(self) -> None:
        """CR-2.4: drop the values as soon as the login runner is done with them."""
        self.username = self.password = ""
        self.totp_secret = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.clear()

    def __repr__(self) -> str:  # CR-2.2: never printable
        return "Credentials(<redacted>)"


class _FileStore:
    def __init__(self):
        d = settings().data_path
        d.mkdir(parents=True, exist_ok=True)
        self.path = d / "secrets.enc"
        key = os.environ.get("BTA_SECRETS_KEY")
        if not key:
            key_file = d / "secrets.key"
            if not key_file.exists():
                key_file.write_bytes(Fernet.generate_key())
                key_file.chmod(stat.S_IRUSR | stat.S_IWUSR)
            key = key_file.read_bytes().decode()
        self.fernet = Fernet(key)

    def _read(self) -> dict:
        if not self.path.exists():
            return {}
        return json.loads(self.fernet.decrypt(self.path.read_bytes()))

    def _write(self, data: dict) -> None:
        self.path.write_bytes(self.fernet.encrypt(json.dumps(data).encode()))
        self.path.chmod(stat.S_IRUSR | stat.S_IWUSR)

    def get(self, path: str) -> dict | None:
        return self._read().get(path)

    def put(self, path: str, value: dict) -> None:
        data = self._read()
        data[path] = value
        self._write(data)

    def delete(self, path: str) -> None:
        data = self._read()
        data.pop(path, None)
        self._write(data)


def _store() -> _FileStore:
    return _FileStore()


def secret_path(agent_id: str, site_id: str) -> str:
    """CR-1.1: secrets are keyed by agent and site."""
    return f"agents/{agent_id}/sites/{site_id}"


def _audit(agent_id: str, site_id: str, run_id: str | None, action: str, actor: str) -> None:
    db.execute(
        "INSERT INTO credential_audit (agent_id, site_id, run_id, ts, action, actor) VALUES (?, ?, ?, ?, ?, ?)",
        agent_id, site_id, run_id, db.now(), action, actor,
    )


def save(agent_id: str, site_id: str, username: str, password: str, totp_secret: str | None,
         source: str, entered_by: str) -> None:
    """CR-1.4: values go straight to the store. Only a reference row is kept in the app database.

    `source` is "store" (provisioned by an admin) or "manual" (entered by a user on the Credentials screen).
    """
    if totp_secret:
        pyotp.TOTP(totp_secret).now()  # fail early on an invalid secret, without echoing it
    _store().put(secret_path(agent_id, site_id),
                 {"username": username, "password": password, "totp_secret": totp_secret or None})
    db.execute(
        "INSERT INTO credential_refs (agent_id, site_id, secret_path, source, entered_by, status, updated_at) "
        "VALUES (?, ?, ?, ?, ?, 'ok', ?) ON CONFLICT(agent_id, site_id) DO UPDATE SET "
        "secret_path = excluded.secret_path, source = excluded.source, entered_by = excluded.entered_by, "
        "status = 'ok', updated_at = excluded.updated_at",
        agent_id, site_id, secret_path(agent_id, site_id), source, entered_by, db.now(),
    )
    _audit(agent_id, site_id, None, f"saved:{source}", entered_by)


def delete(agent_id: str, site_id: str, actor: str) -> None:
    _store().delete(secret_path(agent_id, site_id))
    db.execute("DELETE FROM credential_refs WHERE agent_id = ? AND site_id = ?", agent_id, site_id)
    _audit(agent_id, site_id, None, "deleted", actor)


def ref(agent_id: str, site_id: str) -> dict | None:
    return db.one("SELECT * FROM credential_refs WHERE agent_id = ? AND site_id = ?", agent_id, site_id)


def exists(agent_id: str, site_id: str) -> bool:
    """CR-1.6: the plan validator checks this before any site is touched."""
    return ref(agent_id, site_id) is not None


def set_status(agent_id: str, site_id: str, status: str) -> None:
    db.update("credential_refs", {"agent_id": agent_id, "site_id": site_id}, status=status, updated_at=db.now())


def fetch(agent_id: str, site_id: str, run_id: str) -> Credentials:
    """CR-2.4: fetched just in time. CR-2.5: each fetch is audit-logged without the value."""
    value = _store().get(secret_path(agent_id, site_id))
    _audit(agent_id, site_id, run_id, "fetched", "credential_service")
    if value is None:
        raise CredentialError(f"no credentials stored for site {site_id}")
    return Credentials(value["username"], value["password"], value.get("totp_secret"))


def totp_code(secret: str) -> str:
    """LG-1.4: codes are generated from the stored secret, by code."""
    return pyotp.TOTP(secret).now()


def mailbox_path(agent_id: str) -> str:
    return f"agents/{agent_id}/mailbox"


def save_mailbox_token(agent_id: str, token: dict, entered_by: str) -> None:
    """LG-1.4a: the agent's read-only Gmail token. It is a secret like a password, so it lives in the same store."""
    _store().put(mailbox_path(agent_id), token)
    _audit(agent_id, "mailbox", None, "saved:store", entered_by)


def has_mailbox(agent_id: str) -> bool:
    return _store().get(mailbox_path(agent_id)) is not None


def mailbox_token(agent_id: str, run_id: str | None) -> dict | None:
    """Audit-logged like any credential fetch (CR-2.5)."""
    _audit(agent_id, "mailbox", run_id, "fetched", "credential_service")
    return _store().get(mailbox_path(agent_id))
