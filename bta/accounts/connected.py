"""Connected accounts (doc 10): OAuth grants a customer gives once. Google is the only provider (CA-1.7).

Tokens live in the secrets store (CA-1.3); only a reference row is kept in the app database. Callers get an
authorized HTTP session, never the token itself.
"""

import json
import os
import time

from bta import db
from bta.accounts import credentials
from bta.config import ROOT, Agent, settings

GOOGLE_SCOPES = {  # CA-1.2: only what's in use
    "gmail": "https://www.googleapis.com/auth/gmail.readonly",
    "sheets": "https://www.googleapis.com/auth/spreadsheets.readonly",
    # TL-1.5 / CA-1.6: for write operations. Sheets has no narrower write scope for existing files.
    "sheets_write": "https://www.googleapis.com/auth/spreadsheets",
    # DR-1.1: find and download files. Restricted scope: needs Google's verification before customers (OQ-10).
    "drive_read": "https://www.googleapis.com/auth/drive.readonly",
}


class NotConnected(Exception):
    pass


def account(customer_id: str, provider: str) -> dict | None:
    return db.one("SELECT * FROM connected_accounts WHERE customer_id = ? AND provider = ?", customer_id, provider)


def connect_google(agent: Agent, client_secrets: str, entered_by: str) -> dict:
    """CA-1.1, admin CLI: Google's consent screen through the installed-app flow (a Desktop client)."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    scopes = list(GOOGLE_SCOPES.values())
    creds = InstalledAppFlow.from_client_secrets_file(client_secrets, scopes).run_local_server(
        port=0, prompt="consent", authorization_prompt_message="")
    return save_google(agent, json.loads(creds.to_json()), entered_by)


# CA-1.1 in the web UI: "Connect Google account" sends the customer to Google's consent screen and back. Pending
# consents are kept in memory by OAuth state (one process, NF-1 deployment), and expire after 10 minutes.
_PENDING: dict[str, tuple] = {}


def _web_flow(state: str | None = None):
    from google_auth_oauthlib.flow import Flow
    cfg = settings().google_oauth
    if not cfg.get("client_file") or not (ROOT / cfg["client_file"]).exists():
        raise NotConnected("autotab-lite's Google OAuth client isn't configured (settings.yaml google_oauth)")
    return Flow.from_client_secrets_file(str(ROOT / cfg["client_file"]), scopes=list(GOOGLE_SCOPES.values()),
                                         redirect_uri=cfg["redirect_uri"], state=state)


def start_google_consent(user_id: str) -> str:
    """Returns the Google consent URL to send the customer to."""
    flow = _web_flow()
    url, state = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="true")
    now = time.time()
    for k in [k for k, v in _PENDING.items() if now - v[2] > 600]:
        _PENDING.pop(k)
    _PENDING[state] = (flow, user_id, now)
    return url


def finish_google_consent(agent: Agent, state: str, code: str) -> dict:
    pending = _PENDING.pop(state, None)
    if pending is None or time.time() - pending[2] > 600:
        raise NotConnected("that Google sign-in expired or wasn't started here; try again")
    flow, user_id, _ = pending
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")  # Google may add openid or reorder scopes
    if flow.redirect_uri.startswith("http://localhost"):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"  # local development only: Google allows http on localhost
    flow.fetch_token(code=code)
    granted = set(flow.credentials.granted_scopes or [])
    missing = [k for k, v in GOOGLE_SCOPES.items() if granted and v not in granted]
    if missing:
        raise NotConnected(f"Google didn't grant: {', '.join(missing)}. Tick every box on the consent screen")
    return save_google(agent, json.loads(flow.credentials.to_json()), user_id)


def save_google(agent: Agent, token: dict, entered_by: str) -> dict:
    """CA-1.3: the token goes to the secrets store; only a reference row is kept."""
    address = _google_address(token)
    credentials.save_connected_token(agent.id, agent.customer_id, "google", token, entered_by)
    path = credentials.connected_path(agent.customer_id, "google")
    db.execute(
        "INSERT INTO connected_accounts (customer_id, provider, account, scopes, secret_path, status, updated_at) "
        "VALUES (?, 'google', ?, ?, ?, 'connected', ?) ON CONFLICT(customer_id, provider) DO UPDATE SET "
        "account = excluded.account, scopes = excluded.scopes, secret_path = excluded.secret_path, "
        "status = 'connected', updated_at = excluded.updated_at",
        agent.customer_id, address, " ".join(sorted(GOOGLE_SCOPES)), path, db.now())
    return account(agent.customer_id, "google")


def _session_from(token: dict):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials
    # The token's own granted scopes: a scope added since the customer connected (CA-1.6) isn't requested on refresh
    return AuthorizedSession(Credentials.from_authorized_user_info(token))


def _google_address(token: dict) -> str:
    r = _session_from(token).get("https://gmail.googleapis.com/gmail/v1/users/me/profile", timeout=10)
    if not r.ok:
        raise NotConnected(f"Google returned HTTP {r.status_code}")
    return r.json()["emailAddress"]


def google_session(agent: Agent, run_id: str | None):
    """CA-1.3: an authorized session for this customer's Google account. Every use is audit-logged."""
    token = credentials.connected_token(agent.id, agent.customer_id, "google", run_id)
    if not token:
        raise NotConnected("no Google account connected; run `bta connect google`")
    return _session_from(token)


def set_status(customer_id: str, provider: str, status: str) -> None:
    db.update("connected_accounts", {"customer_id": customer_id, "provider": provider}, status=status,
              updated_at=db.now())


def check_google(agent: Agent) -> str:
    """CA-1.4: confirms access and returns the account's address, without reading content."""
    r = google_session(agent, None).get("https://gmail.googleapis.com/gmail/v1/users/me/profile", timeout=10)
    if not r.ok:
        set_status(agent.customer_id, "google", "failing")
        raise NotConnected(f"Google returned HTTP {r.status_code}")
    set_status(agent.customer_id, "google", "connected")
    return r.json()["emailAddress"]
