"""Connected accounts and the tools capability (doc 10). Google is faked: no network, no real tokens."""

import json

import pytest

from bta import db
from bta.accounts import connected
from bta.accounts import credentials
from bta.tools import executor as tools
from bta.config import agent_and_role
from tests.test_security import client  # noqa: F401  (the web app test client fixture)

SHEET_URL = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit#gid=0"


class FakeResponse:
    def __init__(self, status, body, content=b""):
        self.status_code, self._body, self.ok, self.content = status, body, 200 <= status < 300, content

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        return self.responses.pop(0)

    def put(self, url, params=None, json=None, timeout=None):
        self.calls.append((url, params, json))
        return self.responses.pop(0)


@pytest.fixture
def google(monkeypatch):
    sessions = []

    def session(agent, run_id):
        credentials.connected_token(agent.id, agent.customer_id, "google", run_id)  # audited, like the real one
        return sessions[0]
    monkeypatch.setattr(connected, "google_session", session)
    return sessions


def test_TL_1_2_GA_1_9_operations_are_checked_against_the_profile_and_role():
    _, role = agent_and_role()
    assert tools.check(role, "google_sheets", "read_range", {"spreadsheet": SHEET_URL, "range": "A1:B2"}) == []
    assert "missing argument(s) range" in tools.check(role, "google_sheets", "read_range", {"spreadsheet": "x"})[0]
    assert "not an operation" in tools.check(role, "google_sheets", "delete_sheet", {})[0]
    assert "has no service profile" in tools.check(role, "dropbox", "read", {})[0]
    role = role.model_copy(update={"allowed_services": []})
    assert any("not allowed for this agent's role" in e for e in tools.check(
        role, "google_sheets", "list_sheets", {"spreadsheet": SHEET_URL}))


def test_TL_1_3_read_range_runs_by_code_with_the_connected_account(google):
    agent, _ = agent_and_role()
    google.append(FakeSession([FakeResponse(200, {"range": "History!A1:C2", "values": [["Month", "Unit A"],
                                                                                        ["Sep", "40%"]]})]))
    out = tools.run(agent, "google_sheets", "read_range", {"spreadsheet": SHEET_URL, "range": "History!A1:C2"}, "r1")
    assert out == {"range": "History!A1:C2", "values": [["Month", "Unit A"], ["Sep", "40%"]]}
    url, params = google[0].calls[0]
    assert "/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/values/History%21A1%3AC2" in url
    assert db.one("SELECT * FROM credential_audit WHERE site_id = 'connected:google' AND run_id = 'r1'")  # CA-1.3


def test_TL_1_6_one_retry_on_rate_limit_then_errors_stop(google):
    agent, _ = agent_and_role()
    google.append(FakeSession([FakeResponse(429, {}), FakeResponse(200, {"properties": {"title": "Utilities"},
                                                                         "sheets": []})]))
    assert tools.run(agent, "google_sheets", "list_sheets", {"spreadsheet": SHEET_URL}, None)["title"] == "Utilities"
    google[0] = FakeSession([FakeResponse(404, {})])
    with pytest.raises(tools.ToolError, match="isn't shared with the connected account"):
        tools.run(agent, "google_sheets", "list_sheets", {"spreadsheet": SHEET_URL}, None)
    google[0] = FakeSession([FakeResponse(401, {})])
    with pytest.raises(connected.NotConnected):  # CA-1.5
        tools.run(agent, "google_sheets", "list_sheets", {"spreadsheet": SHEET_URL}, None)


def test_CA_1_3_without_a_connected_account_nothing_runs():
    agent, _ = agent_and_role()
    with pytest.raises(connected.NotConnected, match="bta connect google"):
        connected.google_session(agent, None)


def test_CA_1_3_tokens_stay_in_the_secrets_store():
    agent, _ = agent_and_role()
    credentials.save_connected_token(agent.id, agent.customer_id, "google",
                                     {"refresh_token": "fake-refresh-token-xyz"}, "test")
    assert credentials.connected_token(agent.id, agent.customer_id, "google", None)["refresh_token"]
    db_text = json.dumps(db.query("SELECT * FROM connected_accounts")) + json.dumps(
        db.query("SELECT * FROM credential_audit"))
    assert "fake-refresh-token-xyz" not in db_text


def test_CH_2_4_gmail_channel_reads_through_the_connected_account(google, make_ctx):
    from bta.accounts import channels
    from bta.config import VerificationChannel, site_profiles
    agent, _ = agent_and_role()
    channels.save_account(agent, "email", "gmail", "customer@example.test", {}, "test")
    google.append(FakeSession([FakeResponse(200, {"messages": [{"id": "m1"}]}),
                               FakeResponse(200, {"id": "m1", "internalDate": "9999999999000", "snippet": "",
                                                  "payload": {"headers": [{"name": "From", "value": "s@x.test"},
                                                                          {"name": "Subject", "value": "Code 123456"}]}})]))
    ch = VerificationChannel(type="email", sender="s@x.test")
    msgs = channels._messages(make_ctx(), site_profiles()["billing"], ch, 0)
    assert [m.id for m in msgs] == ["m1"] and "123456" in msgs[0].text


def test_CA_1_1_connect_google_button_sends_the_customer_to_google_and_back(client, monkeypatch):
    from bta.accounts import connected
    from tests.test_security import login
    started = []
    monkeypatch.setattr(connected, "start_google_consent", lambda user_id: started.append(user_id) or
                        "https://accounts.google.com/o/oauth2/auth?state=s1")
    monkeypatch.setattr(connected, "finish_google_consent", lambda agent, state, code: {
        "account": "customer@example.test", "scopes": "gmail sheets"})
    login(client, "alice", "dev-alice")
    assert "Connect Google account" in client.get("/credentials").text
    r = client.get("/connect/google", follow_redirects=False)
    assert r.headers["location"].startswith("https://accounts.google.com/") and started == ["alice"]
    r = client.get("/connect/google/callback?state=s1&code=c1", follow_redirects=False)
    assert r.status_code == 200 and "customer@example.test is connected" in r.text
    from bta.accounts import channels
    from bta.config import agent_and_role
    assert channels.account(agent_and_role()[0].id, "email")["backend"] == "gmail"  # Gmail channel through it
    r = client.get("/connect/google/callback?error=access_denied", follow_redirects=False)
    assert r.status_code == 400 and "cancelled" in r.text
    client.cookies.clear()  # the result shows even when the browser doesn't send the session cookie
    assert "customer@example.test is connected" in client.get("/connect/google/callback?state=s2&code=c2").text


def test_CA_1_1_unknown_or_expired_consent_is_refused():
    from bta.accounts import connected
    agent, _ = agent_and_role()
    with pytest.raises(connected.NotConnected, match="expired or wasn't started here"):
        connected.finish_google_consent(agent, "never-started", "code")


def test_TL_1_5_TL_1_6_writes_never_overwrite_or_retry_and_are_read_back(google):
    agent, _ = agent_and_role()
    args = {"spreadsheet": SHEET_URL, "range": "S!A1", "values": '[["x"]]'}
    google.append(FakeSession([FakeResponse(200, {"values": [["y"]]})]))
    with pytest.raises(tools.ToolError, match="never overwrite"):
        tools.run(agent, "google_sheets", "update_range", args, None)
    assert len(google[0].calls) == 1  # nothing was written
    google[0] = FakeSession([FakeResponse(200, {}), FakeResponse(200, {}), FakeResponse(200, {"values": [["y"]]})])
    with pytest.raises(tools.ToolError, match="read-back"):
        tools.run(agent, "google_sheets", "update_range", args, None)
    google[0] = FakeSession([FakeResponse(200, {}), FakeResponse(503, {})])
    with pytest.raises(tools.ToolError):
        tools.run(agent, "google_sheets", "update_range", args, None)
    assert len(google[0].calls) == 2  # the failed write wasn't retried


# --- Google Drive (DR-1.x) ------------------------------------------------------------------------------------------

DRIVE_ID = "1DrIvEfIlEiDaBcDeFgHiJkLmNoPqRsT"


def test_DR_1_1_find_files_is_a_read_with_the_connected_account(google):
    agent, role = agent_and_role()
    assert tools.check(role, "google_drive", "find_files", {"name": "Form"}) == []
    google.append(FakeSession([FakeResponse(200, {"files": [{"id": DRIVE_ID, "name": "Form A.pdf",
                                                             "mimeType": "application/pdf"}]})]))
    out = tools.run(agent, "google_drive", "find_files", {"name": "Form's"}, None)
    assert out["files"][0]["name"] == "Form A.pdf"
    q = google[0].calls[0][1]["q"]
    assert "name contains 'Form\\'s'" in q and "trashed = false" in q  # the name is escaped, never query syntax


def test_DR_1_2_DR_1_3_download_by_exact_name_copies_into_the_store_without_overwriting(google):
    from bta.tools import files
    agent, _ = agent_and_role()
    meta = {"id": DRIVE_ID, "name": "Form A.pdf", "mimeType": "application/pdf"}
    google.append(FakeSession([FakeResponse(200, {"files": [meta]}), FakeResponse(200, {}, b"%PDF-1 one"),
                               FakeResponse(200, {"files": [meta]}), FakeResponse(200, {}, b"%PDF-1 two")]))
    first = tools.run(agent, "google_drive", "download", {"file": "Form A.pdf"}, "run1")
    second = tools.run(agent, "google_drive", "download", {"file": "Form A.pdf"}, "run2")
    assert first["file"] == "Form A.pdf" and second["file"] == "Form A (2).pdf"
    assert google[0].calls[1][1] == {"alt": "media"}
    stored = files.resolve(agent.customer_id, "Form A.pdf")
    assert files.read(stored) == b"%PDF-1 one" and stored["run_id"] == "run1"
    assert stored["origin"]["drive_id"] == DRIVE_ID


def test_DR_1_2_a_name_must_match_one_file_and_a_google_doc_is_exported_as_pdf(google):
    agent, _ = agent_and_role()
    two = [{"id": DRIVE_ID, "name": "Form", "mimeType": "application/pdf"}] * 2
    doc = {"id": DRIVE_ID, "name": "Form B", "mimeType": "application/vnd.google-apps.document"}
    google.append(FakeSession([FakeResponse(200, {"files": []}), FakeResponse(200, {"files": two}),
                               FakeResponse(200, doc), FakeResponse(200, {}, b"%PDF-1 doc")]))
    with pytest.raises(tools.ToolError, match="no PDF or Google Doc named"):
        tools.run(agent, "google_drive", "download", {"file": "Nope"}, None)
    with pytest.raises(tools.ToolError, match="2 files in Google Drive"):
        tools.run(agent, "google_drive", "download", {"file": "Form"}, None)
    out = tools.run(agent, "google_drive", "download",
                    {"file": f"https://docs.google.com/document/d/{DRIVE_ID}/edit"}, None)
    assert out["file"] == "Form B.pdf" and google[0].calls[-1][0].endswith(f"{DRIVE_ID}/export")


def test_DR_1_1_CA_1_6_a_missing_drive_scope_asks_for_a_new_consent(google):
    agent, _ = agent_and_role()
    google.append(FakeSession([FakeResponse(403, {"error": {"message": "Request had insufficient authentication scopes."}})]))
    with pytest.raises(connected.NotConnected, match="connect Google again"):
        tools.run(agent, "google_drive", "find_files", {"name": "x"}, None)
