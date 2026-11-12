"""The conversation with the team by email (doc 09 CV-1, milestone 8e-a), on the sandbox's agent mailbox, and Gmail
drafts (doc 10 GM-1) against a fake Gmail API. Neutral, made-up messages and addresses only."""

import base64
import email
import email.policy
import json
import urllib.request

import pytest

from bta import db
from bta.accounts import channels, connected, conversation, credentials
from bta.config import agent_and_role
from bta.engine.planner import Conflicts, Plan
from bta.tools import executor as tools
from bta.tools import files
from tests.conftest import SANDBOX_PORT
from tests.test_pdf import make_pdf

SB = f"http://127.0.0.1:{SANDBOX_PORT}"
MEMBER = "member@example.test"


def post(path: str, body: dict) -> dict:
    req = urllib.request.Request(f"{SB}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.load(r)


def outbox() -> list[dict]:
    with urllib.request.urlopen(f"{SB}/__sandbox/agent_outbox", timeout=5) as r:
        return json.load(r)["messages"]


@pytest.fixture
def talk(sandbox, fake_llm):
    agent, _ = agent_and_role()
    channels.save_account(agent, "email", "sandbox", "agent@example.test", {"url": SB}, "test")
    conversation.set_member_email(agent.manager_id, MEMBER)
    fake_llm.responses["Conflicts"] = Conflicts(conflicts=[])
    return agent


def email_in(subject="", body="", sender=MEMBER, thread=None, auth="pass") -> dict:
    return post("/__sandbox/agent_inbox", {"from": sender, "subject": subject, "body": body, "thread": thread,
                                           "auth": auth})


def runs() -> list[dict]:
    return db.query("SELECT * FROM runs ORDER BY created_at")


# --- the parts, by code ---------------------------------------------------------------------------------------------

def test_CV_1_3_sender_check_needs_spf_or_dkim_for_the_senders_domain():
    ok = "mx.example; dkim=pass header.i=@example.test header.s=s1; spf=fail smtp.mailfrom=other.test"
    assert conversation.sender_verified(ok, "a@example.test")
    assert conversation.sender_verified("spf=pass (sender ok) smtp.mailfrom=a@mail.example.test", "a@mail.example.test")
    assert not conversation.sender_verified("dkim=pass header.i=@evil.test; spf=fail", "a@example.test")
    assert not conversation.sender_verified("", "a@example.test")


def test_CV_1_9_quoted_text_is_left_out_and_numbered_answers_split():
    reply = "1. Twelve\n2. The north one\nsecond line\n\nOn Mon, Jan 5, 2026 at 9:00 AM Agent <a@x.test>\nwrote:\n> 1. How many?"
    text = conversation.strip_quoted(reply)
    assert "How many" not in text and conversation.numbered_answers(text, 2) == ["Twelve", "The north one second line"]
    assert conversation.numbered_answers("just one answer", 2) is None
    assert conversation.numbered_answers("Yes, go ahead.", 1) == ["Yes, go ahead."]


def test_CV_1_8_a_status_question_may_plan_no_steps_when_it_answers():
    from bta.engine.validator import validate
    from bta.config import site_profiles
    agent, role = agent_and_role()
    assert any("no subtasks" in e for e in validate(Plan(status="ok"), agent, role, site_profiles(), []))
    assert not any("no subtasks" in e for e in validate(Plan(status="ok", summary="Nothing is due."), agent, role,
                                                         site_profiles(), []))


# --- end to end on the sandbox mailbox ------------------------------------------------------------------------------

def test_CV_1_2_CV_1_5_CV_1_8_an_emailed_task_runs_and_the_answer_comes_back_in_its_thread(talk, fake_llm):
    fake_llm.responses["Plan"] = Plan(status="ok", summary="Two items are due this month; nothing is overdue.")
    sent = email_in("Where are we with items?", "Agent, what's pending?")
    assert conversation.poll(since=0)
    run = runs()[-1]
    assert run["user_id"] == talk.manager_id and "what's pending" in run["prompt"] and run["status"] == "completed"
    reply = [m for m in outbox() if m["to"] == MEMBER][-1]
    assert reply["thread"] == sent["thread"] and reply["in_reply_to"] == sent["header_id"]  # CV-1.5: in its thread
    assert "Two items are due" in reply["body"] and f"/runs/{run['id']}" in reply["body"]
    assert [m["kind"] for m in db.query("SELECT kind FROM messages ORDER BY id")] == ["task", "run_report"]  # CV-1.7
    assert any(e["type"] == "message" for e in db.events(run["id"]))


def test_CV_1_2_CV_1_3_strangers_and_failed_sender_checks_are_ignored_unread(talk, fake_llm):
    email_in("Do something", "please", sender="someone@elsewhere.test")
    email_in("Do something", "please", auth="fail")
    conversation.poll(since=0)
    assert runs() == [] and outbox() == [] and not any(k for (k, _) in fake_llm.calls)  # never read by a model
    kinds = [m["kind"] for m in db.query("SELECT kind, subject FROM messages")]
    assert kinds == ["ignored", "ignored: sender check failed"]
    assert all(m["subject"] == "" for m in db.query("SELECT subject FROM messages"))  # content isn't kept


def test_CV_1_4_an_emailed_secret_is_dropped_and_the_sender_warned(talk, fake_llm):
    email_in("Login", "the password is: hunter2-Secret!")
    conversation.poll(since=0)
    assert runs() == [] and "password" in outbox()[-1]["body"] and not fake_llm.calls


def test_CV_1_9_TE_2_3a_questions_go_out_numbered_and_a_threaded_reply_answers_them(talk, fake_llm):
    asked = Plan(status="needs_info", missing_info=["a", "b"], questions=[
        {"text": "Which place?", "resolves": "place"}, {"text": "By when?", "resolves": "date"}])
    fake_llm.responses["Plan"] = [asked, Plan(status="ok", summary="Noted: place A, by Friday.")]
    sent = email_in("Next steps", "What needs doing?")
    conversation.poll(since=0)
    run = runs()[-1]
    assert run["status"] == "waiting_for_answer"
    q = outbox()[-1]
    assert q["thread"] == sent["thread"] and "1. Which place?" in q["body"] and "2. By when?" in q["body"]

    email_in("Re: Next steps", "just place A", thread=sent["thread"])  # CV-1.9: not one answer per question
    conversation.poll(since=0)
    assert db.get_run(run["id"])["status"] == "waiting_for_answer" and "numbered" in outbox()[-1]["body"]

    email_in("Re: Next steps", "1. Place A\n2. Friday\n\nOn Tue, the agent wrote:\n> 1. Which place?",
             thread=sent["thread"])
    conversation.poll(since=0)
    run = db.get_run(run["id"])
    assert run["status"] == "completed" and [a["answer"] for a in run["answers"]] == ["Place A", "Friday"]
    assert "Noted: place A" in outbox()[-1]["body"] and len(runs()) == 1  # answered, not a new task


def test_CV_1_9_a_message_in_no_question_thread_is_a_new_task(talk, fake_llm):
    fake_llm.responses["Plan"] = Plan(status="ok", summary="Done.")
    first = email_in("One", "first task")
    conversation.poll(since=0)
    email_in("Re: One", "and another thing", thread=first["thread"])
    conversation.poll(since=0)
    assert len(runs()) == 2 and runs()[-1]["prompt"].endswith("and another thing")


def test_CV_1_5_notices_from_before_a_member_chose_email_stay_in_app(sandbox, fake_llm):
    agent, _ = agent_and_role()
    channels.save_account(agent, "email", "sandbox", "agent@example.test", {"url": SB}, "test")
    db.notify(agent.manager_id, None, "change_set", "An older notice.")
    conversation.set_member_email(agent.manager_id, MEMBER)
    db.notify(agent.manager_id, None, "change_set", "A new notice.")
    conversation.deliver(agent)
    assert [m["body"].split("\n")[0] for m in outbox()] == ["A new notice."]


def test_CV_1_5_members_who_prefer_in_app_get_no_email(talk, fake_llm):
    db.execute("UPDATE member_channels SET preferred = 0")
    db.notify(talk.manager_id, None, "change_set", "Change set x waits for your review.")
    conversation.deliver(talk)
    assert outbox() == []


# --- Gmail drafts (GM-1) --------------------------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code, self._body, self.ok = status, body or {}, 200 <= status < 300

    def json(self):
        return self._body


class FakeGmail:
    """Drafts in memory, answering the calls create_draft makes."""

    def __init__(self):
        self.drafts: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []

    def request(self, method, url, params=None, json=None, timeout=None):
        self.calls.append((method, url))
        path = url.split("/users/me")[1]
        if method == "GET" and path == "/drafts":
            return FakeResponse(200, {"drafts": [{"id": i} for i in self.drafts]} if self.drafts else {})
        if method == "POST" and path == "/drafts":
            did = f"d{len(self.drafts) + 1}"
            msg = email.message_from_bytes(base64.urlsafe_b64decode(json["message"]["raw"]), policy=email.policy.default)
            parts = [{"filename": p.get_filename()} for p in msg.walk() if p.get_filename()]
            self.drafts[did] = {"id": did, "message": {"payload": {
                "headers": [{"name": "To", "value": msg["To"]}, {"name": "Subject", "value": msg["Subject"]}],
                "parts": parts}}, "body": msg.get_body(("plain",)).get_content()}
            return FakeResponse(200, {"id": did})
        if method == "GET" and path.startswith("/drafts/"):
            return FakeResponse(200, self.drafts[path.split("/")[2]])
        return FakeResponse(400)


@pytest.fixture
def gm(monkeypatch, tmp_path):
    fake = FakeGmail()
    monkeypatch.setattr(connected, "google_session", lambda agent, run_id: fake)
    agent, _ = agent_and_role()
    files.add(agent.customer_id, make_pdf(tmp_path / "form.pdf", "Form A"), None, "admin")
    return fake


def draft(**args):
    agent, _ = agent_and_role()
    return tools.run(agent, "gmail", "create_draft", {"to": "office@example.test", "subject": "Form for place A",
                                                      "body": "Hello, the form is attached.", **args}, "run1")


def test_GM_1_1_GM_1_2_a_draft_with_its_file_is_created_and_read_back(gm):
    out = draft(files="form.pdf")
    assert out["to"] == ["office@example.test"] and out["files"] == ["form.pdf"] and "sends it" in out["next"]
    assert not any("/send" in url for _, url in gm.calls)  # GM-1.1: never sent
    with pytest.raises(tools.ToolError, match="already exists"):  # GM-1.2 / TL-1.7
        draft(files="form.pdf")


def test_GM_1_1_there_is_no_send_operation_and_drafting_is_create_draft():
    from bta.config import service_profiles
    p = service_profiles()["gmail"]
    assert list(p.operations) == ["create_draft"] and p.operations["create_draft"].action_type == "create_draft"
    agent, _ = agent_and_role()
    with pytest.raises(tools.ToolError):
        tools.run(agent, "gmail", "send", {"to": "a@example.test"}, None)


def test_GM_1_3_GM_1_4_bad_addresses_secrets_and_non_pdf_files_stop_before_anything_is_created(gm, tmp_path):
    with pytest.raises(tools.ToolError, match="email addresses"):
        draft(to="not an address")
    with pytest.raises(tools.ToolError, match="secret"):
        draft(body="the password is: hunter2-Secret!")
    agent, _ = agent_and_role()
    (tmp_path / "rows.csv").write_text("a,b\n1,2\n")
    files.add(agent.customer_id, tmp_path / "rows.csv", None, "admin")
    with pytest.raises(tools.ToolError, match="isn't a PDF"):
        draft(files="rows.csv")
    assert gm.drafts == {}
