"""Connected accounts (doc 10): OAuth grants a customer gives once. Google, and DocuSign (CA-1.9).

Tokens live in the secrets store (CA-1.3); only a reference row is kept in the app database. Callers get an
authorized HTTP session, never the token itself.
"""

import json
import os
import re
import secrets
import time
import urllib.parse

from bta import db
from bta.accounts import credentials
from bta.config import ROOT, Agent, settings

GOOGLE_SCOPES = {  # CA-1.2: only what's in use
    "gmail": "https://www.googleapis.com/auth/gmail.readonly",
    # GM-1 drafts and CV-1.5 messages to the team. The agent has no send operation (GM-1.1); the platform sends.
    "gmail_compose": "https://www.googleapis.com/auth/gmail.compose",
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
    with open(client_secrets) as f:
        if "installed" not in json.load(f):  # a Web client's redirect addresses don't fit this flow's random port
            raise NotConnected("this OAuth client isn't a Desktop app client; create one in the Google Cloud console "
                               "(APIs & Services > Credentials > Create OAuth client ID > Desktop app) and pass its JSON")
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
    return _save_row(agent.customer_id, "google", address, " ".join(sorted(GOOGLE_SCOPES)))


def _save_row(customer_id: str, provider: str, address: str, scopes: str) -> dict:
    db.execute(
        "INSERT INTO connected_accounts (customer_id, provider, account, scopes, secret_path, status, updated_at) "
        "VALUES (?, ?, ?, ?, ?, 'connected', ?) ON CONFLICT(customer_id, provider) DO UPDATE SET "
        "account = excluded.account, scopes = excluded.scopes, secret_path = excluded.secret_path, "
        "status = 'connected', updated_at = excluded.updated_at",
        customer_id, provider, address, scopes, credentials.connected_path(customer_id, provider), db.now())
    return account(customer_id, provider)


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


# --- DocuSign (CA-1.9): Authorization Code Grant. The customer signs in to their own DocuSign account and approves
# autotab-lite's app; envelopes are then created in that account. ------------------------------------------------

DOCUSIGN_SCOPES = "signature extended"  # extended: the refresh token is renewed on use instead of expiring
_PENDING_DS: dict[str, tuple[str, float]] = {}


def _docusign_app() -> tuple[dict, str, str]:
    """autotab-lite's DocuSign app: settings, its integration key, and its secret key (from a git-ignored file)."""
    cfg = settings().docusign_oauth
    path = ROOT / cfg.get("client_file", "")
    if not cfg.get("client_file") or not path.exists():
        raise NotConnected("autotab-lite's DocuSign app isn't configured (settings.yaml docusign_oauth)")
    app = json.loads(path.read_text())
    return cfg, app["integration_key"], app["secret_key"]


def start_docusign_consent(user_id: str) -> str:
    """Returns DocuSign's consent address to send the customer to."""
    cfg, key, _ = _docusign_app()
    now = time.time()
    for k in [k for k, v in _PENDING_DS.items() if now - v[1] > 600]:
        _PENDING_DS.pop(k)
    state = secrets.token_urlsafe(24)
    _PENDING_DS[state] = (user_id, now)
    return f"{cfg['auth_server']}/oauth/auth?" + urllib.parse.urlencode({
        "response_type": "code", "scope": DOCUSIGN_SCOPES, "client_id": key, "redirect_uri": cfg["redirect_uri"],
        "state": state})


def _docusign_token(form: dict) -> dict:
    import requests
    cfg, key, secret = _docusign_app()
    r = requests.post(f"{cfg['auth_server']}/oauth/token", data=form, auth=(key, secret), timeout=20)
    if not r.ok:
        raise NotConnected(f"DocuSign refused the sign-in (HTTP {r.status_code})")
    t = r.json()
    return {"access_token": t["access_token"], "refresh_token": t.get("refresh_token", form.get("refresh_token")),
            "expires_at": time.time() + int(t.get("expires_in", 3600))}


def _docusign_user(access_token: str) -> dict:
    import requests
    cfg, _, _ = _docusign_app()
    r = requests.get(f"{cfg['auth_server']}/oauth/userinfo", headers={"Authorization": f"Bearer {access_token}"},
                     timeout=20)
    if not r.ok:
        raise NotConnected(f"DocuSign returned HTTP {r.status_code}")
    return r.json()


def finish_docusign_consent(agent: Agent, state: str, code: str) -> dict:
    pending = _PENDING_DS.pop(state, None)
    if pending is None or time.time() - pending[1] > 600:
        raise NotConnected("that DocuSign sign-in expired or wasn't started here; try again")
    token = _docusign_token({"grant_type": "authorization_code", "code": code})
    user = _docusign_user(token["access_token"])
    accounts = user.get("accounts") or []
    acct = next((a for a in accounts if a.get("is_default")), accounts[0] if accounts else None)
    if acct is None:
        raise NotConnected("that DocuSign user has no eSignature account")
    token.update(account_id=acct["account_id"], base_uri=acct["base_uri"])
    credentials.save_connected_token(agent.id, agent.customer_id, "docusign", token, pending[0])
    return _save_row(agent.customer_id, "docusign", f"{user.get('email', '')} ({acct.get('account_name', '')})",
                     DOCUSIGN_SCOPES)


def docusign_session(agent: Agent, run_id: str | None):
    """CA-1.3: an authorized session and the account's API address. The token is refreshed when it's about to
    expire; a refused refresh marks the account failing (CA-1.5)."""
    import requests
    token = credentials.connected_token(agent.id, agent.customer_id, "docusign", run_id)
    if not token:
        raise NotConnected("no DocuSign account connected; connect it on the Credentials and channels page")
    if token["expires_at"] - 120 < time.time():
        try:
            fresh = _docusign_token({"grant_type": "refresh_token", "refresh_token": token["refresh_token"]})
        except NotConnected:
            set_status(agent.customer_id, "docusign", "failing")
            raise NotConnected("DocuSign no longer accepts the connected account; connect it again")
        token.update(fresh)
        credentials.save_connected_token(agent.id, agent.customer_id, "docusign", token, "token_refresh")
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {token['access_token']}"
    return session, f"{token['base_uri']}/restapi/v2.1/accounts/{token['account_id']}"


def check_docusign(agent: Agent) -> str:
    """CA-1.4: confirms access and returns the account, without reading envelopes."""
    session, base = docusign_session(agent, None)
    r = session.get(base, timeout=20)
    if not r.ok:
        set_status(agent.customer_id, "docusign", "failing")
        raise NotConnected(f"DocuSign returned HTTP {r.status_code}")
    set_status(agent.customer_id, "docusign", "connected")
    return r.json().get("accountName", "")


# --- Twilio, the texts provider (SM-1.1; TODO(OQ-8): chosen for testing, procurement pending) -------------------

TWILIO_API = "https://api.twilio.com/2010-04-01"
TWILIO_NAMES = {  # what each value is usually called in a .env file, most specific first
    "account_sid": ("TWILIO_ACCOUNT_SID", "ACCOUNT_SID"),
    "auth_token": ("TWILIO_AUTH_TOKEN", "TWILIO_TOKEN", "AUTH_TOKEN"),
    "api_key": ("TWILIO_API_KEY", "TWILIO_API_KEY_SID", "TWILIO_KEY_SID"),   # an API key pair instead of the auth token
    "api_secret": ("TWILIO_API_SECRET", "TWILIO_API_KEY_SECRET", "TWILIO_CLIENT_SECRET"),
    "from": ("TWILIO_FROM_NUMBER", "TWILIO_PHONE_NUMBER", "TWILIO_NUMBER", "TWILIO_FROM"),
    "test_to": ("TEXTS_TEST_TO", "TWILIO_TEST_TO", "TWILIO_TO_NUMBER", "TEST_PHONE_NUMBER"),
}


def _guess(key: str, value: str) -> str | None:
    """Which Twilio value a variable holds when its name isn't one of the usual ones: by name, then by shape."""
    k = key.upper()
    if value.startswith("AC") and re.fullmatch(r"AC[0-9a-f]{32}", value):
        return "account_sid"
    if value.startswith("SK") and re.fullmatch(r"SK[0-9a-f]{32}", value):
        return "api_key"
    if "SID" in k:
        return "account_sid"
    if "TWILIO" in k and "SECRET" in k:
        return "api_secret"
    if ("TOKEN" in k or "SECRET" in k) and ("TWILIO" in k or "AUTH" in k):  # not another service's token
        return "auth_token"
    if re.fullmatch(r"\+?[\d\s().-]{10,}", value):
        return "test_to" if re.search(r"TEST|(^|_)TO($|_)|MY|OWN|PERSONAL|MOBILE|CELL", k) else "from"
    return None


def env_file(path: str) -> dict[str, str]:
    """A .env file's variables. Nothing is printed or logged."""
    found = {}
    for line in open(path, encoding="utf-8").read().splitlines():
        key, sep, value = line.strip().removeprefix("export ").partition("=")
        if sep and key.strip() and not key.strip().startswith("#"):
            found[key.strip()] = value.strip().strip("'\"")
    return found


def env_values(path: str) -> tuple[dict[str, str], dict[str, str]]:
    """The Twilio values in a .env file, and the variable each came from: the usual names first, then a guess from
    the name or the value's shape. Only names are ever shown."""
    found = env_file(path)
    values, source = {k: "" for k in TWILIO_NAMES}, {}
    for k, names in TWILIO_NAMES.items():
        name = next((n for n in names if found.get(n)), None)
        if name:
            values[k], source[k] = found[name], name
    for name, v in sorted(found.items(), key=lambda kv: "TWILIO" not in kv[0].upper()):  # Twilio's own names first
        k = _guess(name, v) if v and name not in source.values() else None
        if k and not values[k]:
            values[k], source[k] = v, name
    return values, source


def twilio_missing(values: dict) -> list[str]:
    """What sending still needs: the account SID, its auth token or an API key pair, a sending number, a test number."""
    need = ["account_sid", "from", "test_to"]
    if values.get("api_key") or values.get("api_secret"):
        need += ["api_key", "api_secret"]
    else:
        need += ["auth_token"]
    return [k for k in need if not values.get(k)]


def twilio_auth(secret: dict) -> tuple[str, str]:
    """Basic auth for Twilio's API: an API key pair when there is one, else the account SID and auth token."""
    if secret.get("api_key") and secret.get("api_secret"):
        return secret["api_key"], secret["api_secret"]
    return secret["account_sid"], secret["auth_token"]


def check_twilio(secret: dict) -> str:
    """CA-1.4: confirms the account answers, without sending anything. Returns the sending number, masked. It asks
    for messages, not the account: a restricted API key may reach only the endpoints texting uses."""
    import requests
    r = requests.get(f"{TWILIO_API}/Accounts/{secret['account_sid']}/Messages.json?PageSize=1",
                     auth=twilio_auth(secret), timeout=20)
    if r.status_code in (401, 403, 404):
        raise NotConnected("Twilio didn't accept the account SID with that auth token or API key")
    r.raise_for_status()
    return f"••••{re.sub(r'\D', '', secret['from'])[-4:]}"


def connect_twilio(agent: Agent, values: dict[str, str], entered_by: str) -> dict:
    """SM-1.1: Twilio's keys go straight to the secrets store (CR-1.4). `test_to`, while set, receives every text
    instead of its recipient: testing reaches no one else."""
    secret = {k: str(values.get(k) or "").strip() for k in TWILIO_NAMES}
    missing = [k for k in twilio_missing(secret) if k != "test_to"]
    if missing:
        raise NotConnected(f"missing {', '.join(missing)}")
    shown = check_twilio(secret)
    credentials.save_connected_token(agent.id, agent.customer_id, "twilio", secret, entered_by)
    return _save_row(agent.customer_id, "twilio", shown, "sms test" if secret["test_to"] else "sms")


def twilio_secret(agent: Agent, run_id: str | None) -> dict:
    secret = credentials.connected_token(agent.id, agent.customer_id, "twilio", run_id)
    if not secret:
        raise NotConnected("texting isn't connected: run `bta connect twilio --env-file <file>`")
    return secret
