"""Secret detection, credential handling (doc 03), and app access (NF-1)."""

import json
import stat

import pytest

from bta import db
from bta.accounts import credentials
from bta.engine import orchestrator
from bta.config import agent_and_role, settings, users
from bta.safety.sensitive import find_secrets, scrub


@pytest.mark.parametrize("prompt", [
    "Log in with password: hunter2 and create the charge",
    "my passcode is 1234-abcd",
    "use api key sk-abcdefghijklmnopqrstuvwxyz123456",
    "Charge card 4111 1111 1111 1111 for the fee",
    "SSN 123-45-6789",
    "TOTP secret: JBSWY3DPEHPK3PXP",
])
def test_CR_2_7_prompts_with_secrets_are_rejected_and_not_stored(prompt):
    with pytest.raises(orchestrator.PromptRejected, match="Credentials screen"):
        orchestrator.submit(prompt, "alice")
    assert db.query("SELECT * FROM runs") == []


def test_CR_2_7_ordinary_prompts_are_not_flagged():
    assert find_secrets("Create charges for INV-1002 15.00 dated 10/20/2026 and project OPS-114, total 1234.50") == []
    assert find_secrets("Reset the password policy notes on the wiki") == []


def test_CR_2_2_scrub_redacts_secrets_from_log_text():
    text = scrub("failed with password: hunter2 for card 4111111111111111")
    assert "hunter2" not in text and "4111111111111111" not in text and "[REDACTED]" in text


def test_CR_1_1_CR_1_4_CR_2_6_secrets_are_encrypted_at_rest_and_keyed_by_agent_and_site():
    credentials.save("agent-1", "billing", "user@example.test", "fake-pass-123", None, "manual", "alice")
    ref = credentials.ref("agent-1", "billing")
    assert ref["secret_path"] == "agents/agent-1/sites/billing"
    assert "fake-pass-123" not in json.dumps(ref)  # only a reference is stored in the app database
    blob = (settings().data_path / "secrets.enc").read_bytes()
    assert b"fake-pass-123" not in blob and b"user@example.test" not in blob
    key = settings().data_path / "secrets.key"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert not (settings().data_path / "bta.sqlite3").read_bytes().count(b"fake-pass-123")


def test_CR_1_1b_an_agent_uses_another_agents_logins_only_when_its_config_says_so(monkeypatch):
    from bta.config import agents
    borrower = next(a for a, _ in agents().values() if a.id != "agent-1")
    credentials.save("agent-1", "billing", "user@example.test", "fake-pass-123", None, "store", "admin")
    assert not credentials.exists(borrower.id, "billing")  # never by default
    monkeypatch.setattr(borrower, "logins_from", "agent-1")
    assert credentials.exists(borrower.id, "billing") and credentials.accounts(borrower.id, "billing") == [""]
    with credentials.fetch(borrower.id, "billing", "run-2") as c:
        assert c.password == "fake-pass-123"
    [audit] = db.query("SELECT * FROM credential_audit WHERE run_id = 'run-2'")
    assert audit["agent_id"] == borrower.id and audit["action"] == "fetched:login of agent-1"  # audited as the user
    credentials.save(borrower.id, "billing", "user@example.test", "fake-pass-456", None, "manual", "mgr")
    with credentials.fetch("agent-1", "billing", "run-3") as c:
        assert c.password == "fake-pass-456"  # a shared login is changed in one place
    monkeypatch.setattr(borrower, "logins_from", "nobody")
    with pytest.raises(credentials.CredentialError, match="logins_from"):
        credentials.exists(borrower.id, "billing")


def test_CR_2_4_CR_2_5_fetch_is_audited_without_the_value_and_cleared_after_use():
    credentials.save("agent-1", "billing", "user@example.test", "fake-pass-123", None, "store", "admin")
    with credentials.fetch("agent-1", "billing", "run-1") as c:
        assert c.password == "fake-pass-123"
        assert "fake-pass-123" not in repr(c)
    assert c.password == "" and c.username == ""
    audit = db.query("SELECT * FROM credential_audit WHERE action = 'fetched'")
    assert audit[0]["agent_id"] == "agent-1" and audit[0]["site_id"] == "billing" and audit[0]["run_id"] == "run-1"
    assert "fake-pass-123" not in json.dumps(db.query("SELECT * FROM credential_audit"))


def test_CR_1_5_credentials_can_be_replaced_and_deleted():
    credentials.save("agent-1", "billing", "a@example.test", "fake-1", None, "manual", "alice")
    credentials.save("agent-1", "billing", "a@example.test", "fake-2", None, "manual", "alice")
    with credentials.fetch("agent-1", "billing", "r") as c:
        assert c.password == "fake-2"
    credentials.delete("agent-1", "billing", "alice")
    assert not credentials.exists("agent-1", "billing")
    with pytest.raises(credentials.CredentialError):
        credentials.fetch("agent-1", "billing", "r")


def test_CR_2_3_browser_profile_never_saves_passwords_or_shows_breach_dialogs(tmp_path):
    from bta.browser.runtime import _disable_password_manager
    (tmp_path / "Default").mkdir()
    (tmp_path / "Default" / "Preferences").write_text(json.dumps({"keep": 1, "profile": {"name": "x"}}))
    _disable_password_manager(tmp_path)
    prefs = json.loads((tmp_path / "Default" / "Preferences").read_text())
    assert prefs["credentials_enable_service"] is False
    assert prefs["profile"]["password_manager_enabled"] is False
    assert prefs["profile"]["password_manager_leak_detection"] is False
    assert prefs["keep"] == 1 and prefs["profile"]["name"] == "x"


def test_LG_1_4_totp_codes_are_generated_from_the_stored_secret():
    import pyotp
    assert credentials.totp_code("JBSWY3DPEHPK3PXP") == pyotp.TOTP("JBSWY3DPEHPK3PXP").now()


# --- web app: CR-1.2, CR-1.3, CR-1.4, CR-1.5, NF-1 ----------------------------------------------------------

@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from bta.web.app import app
    with TestClient(app) as c:
        yield c


def login(client, user, password):
    client.cookies.clear()
    assert client.post("/login", data={"user_id": user, "password": password}, follow_redirects=False).status_code == 303


def test_NF_1_role_based_app_access(client):
    assert client.get("/runs", follow_redirects=False).status_code == 303  # signed out -> login
    login(client, "alice", "dev-alice")
    assert client.get("/admin").status_code == 403
    login(client, "mgr", "dev-mgr")
    assert client.get("/admin").status_code == 403
    login(client, "admin", "dev-admin")
    assert client.get("/admin").status_code == 200


def test_NF_1_managing_an_agent_is_an_assignment_not_a_role():
    from bta.web.auth import can_view_run
    members = users()
    assert {u.role for u in members.values()} <= {"member", "admin"}
    run = {"user_id": "alice"}
    assert can_view_run(members["alice"], run, manager_of="mgr")     # the requester
    assert can_view_run(members["mgr"], run, manager_of="mgr")       # the agent's manager, a member
    assert not can_view_run(members["eval"], run, manager_of="mgr")  # another member
    assert not can_view_run(members["mgr"], run, manager_of="admin")  # not this agent's manager


def test_CR_1_2_CR_1_3_manual_entry_only_for_permitted_sites_via_masked_form(client, monkeypatch):
    from bta.config import site_profiles
    monkeypatch.setattr(site_profiles()["ledger"], "manual_entry_allowed", False)  # whatever the config says today
    login(client, "alice", "dev-alice")
    page = client.get("/credentials").text
    assert 'action="/credentials/billing"' in page and 'action="/credentials/ledger"' not in page
    assert 'name="password" type="password"' in page and 'name="totp_secret" type="password"' in page
    assert client.post("/credentials/ledger", data={"username": "u", "password": "p"}).status_code == 403


def test_CR_1_1_the_credentials_page_links_each_sites_sign_in_page(client):
    from bta.config import site_profiles
    login(client, "alice", "dev-alice")
    page = client.get("/credentials").text
    assert "<th>Sign-in page</th>" in page
    for site in site_profiles().values():
        if site.login_config is not None:
            assert f'href="{site.login_config.login_url}"' in page
            assert site.login_config.login_url.startswith(("http://", "https://"))


def test_CR_1_4_CR_1_5_saved_credentials_are_never_displayed_and_owner_can_delete(client):
    login(client, "alice", "dev-alice")
    client.post("/credentials/billing", data={"username": "fake-user@example.test", "password": "fake-pass-xyz"})
    page = client.get("/credentials").text
    assert "entered manually" in page and "fake-pass-xyz" not in page and "fake-user@example.test" not in page
    login(client, "mgr", "dev-mgr")
    assert client.post("/credentials/billing/delete").status_code == 403
    login(client, "alice", "dev-alice")
    client.post("/credentials/billing/delete")
    assert "missing" in client.get("/credentials").text


def test_CR_2_7_ui_rejects_secret_prompt_without_echoing_it(client):
    login(client, "alice", "dev-alice")
    page = client.post("/runs", data={"prompt": "password: hunter2 then create charge"}).text
    assert "rejected and not saved" in page and "hunter2" not in page
    assert db.query("SELECT * FROM runs") == []


def test_UK_1_5_ui_rejects_secret_knowledge(client):
    login(client, "alice", "dev-alice")
    page = client.post("/knowledge", data={"type": "procedure", "name": "x", "content": "password: hunter2"}).text
    assert "Credentials screen" in page and "hunter2" not in page


def test_GA_3_7_admin_kill_switch_blocks_new_runs(client):
    agent, _ = agent_and_role()
    login(client, "alice", "dev-alice")
    assert client.post("/admin/kill", data={"engage": "on"}).status_code == 403
    login(client, "admin", "dev-admin")
    client.post("/admin/kill", data={"engage": "on"})
    assert db.is_killed(agent.id)
    with pytest.raises(orchestrator.PromptRejected, match="kill switch"):
        orchestrator.submit("List invoices in Ledger", "alice")
    client.post("/admin/kill", data={"engage": "off"})
    assert not db.is_killed(agent.id)


def test_TE_1_1_NF_3_ui_submit_starts_a_background_run_and_restart_recovers(client, monkeypatch):
    started = []

    async def fake_execute(run_id):
        started.append(run_id)
    monkeypatch.setattr(orchestrator, "execute", fake_execute)
    login(client, "alice", "dev-alice")
    r = client.post("/runs", data={"prompt": "From Ledger, list the overdue invoices."}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/live")
    run_id = r.headers["location"].split("/")[2]
    assert started == [run_id]
    orchestrator.recover_interrupted()  # the queued run never finished: a restart makes it resumable
    run = db.get_run(run_id)
    assert run["status"] == "stopped" and run["stop_reason"] == "interrupted" and run["resumable"]
    r = client.post(f"/runs/{run_id}/resume", follow_redirects=False)
    assert r.status_code == 303 and started == [run_id, run_id]


def test_CH_1_3_CH_1_2_credentials_screen_lists_channels_without_secrets(client):
    from bta.accounts import channels
    from bta.config import agent_and_role
    agent, _ = agent_and_role()
    channels.save_account(agent, "email", "imap", "agent@example.test", {"host": "imap.example.test",
                                                                         "password": "fake-app-pass-123"}, "test")
    login(client, "alice", "dev-alice")
    page = client.get("/credentials").text
    assert "Agent channels" in page and "agent@example.test" in page and "ok (imap)" in page
    assert page.count("not supported yet") == 3  # sms, slack, teams: P1 (interface)
    assert "fake-app-pass-123" not in page


def test_NF_7_CR_2_1_the_gemini_api_key_comes_from_the_environment_never_config(monkeypatch):
    from bta.engine import llm
    m = settings().models
    monkeypatch.setattr(m, "provider", "gemini-api")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        llm._base_client("some-model")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-123")
    client = llm._base_client("some-model")
    assert client.api_key == "fake-key-123" and not client.vertexai


def test_NF_5_thinking_is_set_per_model_slot(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from browser_use.llm.messages import UserMessage
    from bta.engine import llm
    m = settings().models
    monkeypatch.setattr(m, "provider", "gemini-api")
    monkeypatch.setattr(m, "thinking", {"executor": "low"})
    monkeypatch.setattr(m, "planner", "gemini-3.5-flash")  # a model Browser Use adds no thinking level to
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-123")

    def sent_config(slot):
        sent = {}

        async def generate_content(model, contents, config):
            sent.update(config)
            return SimpleNamespace(text="ok", usage_metadata=None, candidates=[])

        client = llm.chat(slot, llm.TokenMeter(10 ** 6)).inner
        fake = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
        monkeypatch.setattr(type(client), "get_client", lambda self: fake)
        asyncio.run(client.ainvoke([UserMessage(content="hi")]))
        return sent

    assert sent_config("executor")["thinking_config"] == {"thinking_level": "LOW"}  # Browser Use dropped it before
    assert "thinking_config" not in sent_config("planner")  # not listed: the model's own default


def test_TE_1_5_the_task_is_restated_as_a_brief_the_requester_confirms(client, fake_llm):
    from bta.engine import brief
    login(client, "alice", "dev-alice")
    fake_llm.responses["Brief"] = brief.Brief(goal="See how X is split", sources=["sheet-link"], wanted="an explanation",
                                              assumptions=["cover every tab"])
    page = client.post("/tasks/brief", data={"prompt": "How is X split? sheet-link", "agent_id": "agent-1"}).text
    assert "Goal: See how X is split" in page and "- cover every tab" in page and "none to any site, file or account" in page
    assert "How is X split? sheet-link" in page  # the original stays visible
    assert db.query("SELECT * FROM runs") == []  # nothing is started by reviewing
    sent = [t for k, t in fake_llm.calls if k == "Brief"][0]
    assert "How is X split?" in sent
    client.post("/runs", data={"prompt": "Goal: See how X is split", "original": "How is X split? sheet-link",
                               "agent_id": "agent-1"}, follow_redirects=False)
    run = db.query("SELECT * FROM runs")[0]
    assert run["prompt"] == "Goal: See how X is split" and run["flags"]["original_prompt"] == "How is X split? sheet-link"


def test_TE_1_5_a_secret_is_refused_before_the_brief_reaches_a_model(client, fake_llm):
    login(client, "alice", "dev-alice")
    page = client.post("/tasks/brief", data={"prompt": "password: hunter2 then create charge"}).text
    assert "rejected and not saved" in page and "hunter2" not in page
    assert fake_llm.calls == []


def test_TE_2_14_the_run_page_shows_the_answer_in_the_report(client):
    from bta.config import agent_and_role
    login(client, "admin", "dev-admin")
    agent, _ = agent_and_role()
    run_id = db.create_run(agent.id, "admin", "How is X split?")
    db.update("runs", {"id": run_id}, status="completed", flags={"answer": {"text": "X is split evenly.", "sources": ["subtask 1, rows 1-2"]}})
    from bta.engine import report
    db.update("runs", {"id": run_id}, report=report.build(run_id))
    page = client.get(f"/runs/{run_id}").text
    assert "X is split evenly." in page and "Sources: subtask 1, rows 1-2" in page


def test_TE_1_5a_CR_1_6_the_brief_knows_which_sites_have_a_stored_login_as_the_planner_does(seeded_credentials):
    from bta.engine import brief
    text = brief.context("alice")
    assert "a login is stored; code signs in" in text  # the same site lines the planner gets
    assert "Industry glossary" in text  # the industry's terms, as the planner gets them
    from sandbox.app import FAKE_CREDENTIALS
    for c in FAKE_CREDENTIALS.values():  # never the login itself
        assert c["username"] not in text and c["password"] not in text
