"""Text messages (doc 09 SM-1.6, SM-1.7): the text the agent would send is written, never sent, and only to the
role's text recipients, picked by code. Neutral test pack: parties of kind "helper", matched by skill."""

import pytest

from bta import db
from bta.config import agent_and_role, service_profiles
from bta.engine import report
from bta.engine.planner import Conflicts, Plan
from bta.tools import executor as tools
from tests.test_business import change, seed
from tests.test_engine import run

PHONE = "555-0100-1234"


@pytest.fixture
def helpers():
    seed(change("add", "party", name="Helper A", kinds="helper", skills="skill one, skill two", phone=PHONE),
         change("add", "party", name="Helper B", kinds="helper, other", skills="skill three", phone="555-0100-9999"),
         change("add", "party", name="Party C", kinds="other", skills="skill four", phone="555-0100-5555"))


def text(operation="draft_text", **args):
    agent, _ = agent_and_role()
    return tools.run(agent, "texts", operation, {"to": "skill one", "body": "Place P, item 1: it's broken.", **args},
                     "run1")


def test_SM_1_6_a_text_is_written_not_sent_and_its_number_is_masked(helpers):
    out = text(links="https://example.test/photo1 https://example.test/photo2")
    assert out["to"] == "Helper A" and out["sent"] is False and "Not sent" in out["next"]
    assert out["message"] == "Place P, item 1: it's broken.\nhttps://example.test/photo1\nhttps://example.test/photo2"
    assert PHONE not in str(out) and out["phone"].endswith("1234")
    assert text(body="Place P  : it's broken.. ", links="")["message"] == "Place P: it's broken."  # empty values filled in
    assert text(body="Wait...")["message"] == "Wait..."


def test_SM_1_6_writing_is_create_draft_and_sending_is_an_irreversible_send():
    p = service_profiles()["texts"]
    assert p.operations["draft_text"].action_type == "create_draft" and not p.operations["draft_text"].irreversible
    assert p.operations["send_text"].action_type == "send" and p.operations["send_text"].irreversible
    agent, _ = agent_and_role()
    with pytest.raises(tools.ToolError):
        tools.run(agent, "texts", "page_someone", {"to": "skill one", "body": "x"}, None)


def test_SM_1_7_code_picks_the_one_recipient_by_skill_or_name(helpers):
    assert text(to="Skill Three")["to"] == "Helper B"
    assert text(to="helper b")["to"] == "Helper B"
    assert text(to="needs skill two today")["to"] == "Helper A"  # a skill named in a longer description


def test_SM_1_7_the_requests_own_words_pick_a_term_from_the_list_only(helpers, fake_llm):
    from bta.tools.classify import _Batch
    asked = []

    def answer(value):
        def respond(text):
            asked.append(text)
            return _Batch(rows=[{"index": 0, "values": [{"label": "recipient", "value": value}], "reason": "r"}])
        return respond
    fake_llm.responses["_Batch"] = answer("Skill Three")
    assert text(to="the thing in room 2 stopped working")["to"] == "Helper B"
    assert "skill one" in asked[0] and "skill four" not in asked[0]  # only the recipients' terms are offered
    for value in ("unsure", "skill four", "Party C"):  # unsure, or anything off the list, texts no one
        fake_llm.responses["_Batch"] = answer(value)
        with pytest.raises(tools.ToolError, match="no one to text"):
            text(to="the thing in room 2 stopped working")
    asked.clear()
    with pytest.raises(tools.ToolError, match="no one to text"):
        text(to="555-0100-5555")
    assert not asked  # a number is never taken for a request


def test_SM_1_7_CH_3_1_anyone_off_the_list_is_refused(helpers, fake_llm):
    from bta.tools.classify import _Batch
    fake_llm.responses["_Batch"] = _Batch(rows=[{"index": 0, "values": [{"label": "recipient", "value": "unsure"}],
                                                 "reason": "r"}])
    with pytest.raises(tools.ToolError, match="no one to text"):
        text(to="skill four")  # Party C has the skill but isn't on the list
    with pytest.raises(tools.ToolError, match="no one to text"):
        text(to="Party C")
    with pytest.raises(tools.ToolError, match="no one to text.*skill one, skill three, skill two"):
        text(to="555-0100-5555")  # a number is never a recipient


def test_SM_1_7_several_matches_or_no_number_stop_and_say_why(helpers):
    seed(change("add", "party", name="Helper D", kinds="helper", skills="skill one"))
    with pytest.raises(tools.ToolError, match="several.*Helper A.*Helper D"):
        text(to="skill one")
    with pytest.raises(tools.ToolError, match="no phone"):
        text(to="Helper D")


def test_SM_1_7_a_role_with_no_recipients_texts_no_one(helpers):
    agent, role = agent_and_role()
    role.text_recipients = None
    with pytest.raises(tools.ToolError, match="no one it may text"):
        text()


def test_SM_1_6_CR_2_1_bad_links_secrets_and_long_texts_stop_before_anything_is_written(helpers):
    with pytest.raises(tools.ToolError, match="web addresses"):
        text(links="not-a-link")
    with pytest.raises(tools.ToolError, match="secret"):
        text(body="the password is: hunter2-Secret!")
    with pytest.raises(tools.ToolError, match="characters"):
        text(body="x" * 700)
    with pytest.raises(tools.ToolError, match="no body"):
        text(body=" ")


def test_SM_1_6_a_run_writes_one_text_per_row_and_the_report_shows_them_as_not_sent(fake_llm, helpers):
    fake_llm.responses.update({"Conflicts": Conflicts(conflicts=[]), "Plan": Plan(status="ok", extracted_inputs=[
        {"name": "items", "columns": ["what", "need"], "rows": [["item 1", "skill one"], ["item 2", "skill three"]]}],
        subtasks=[{"kind": "tool", "site_id": None, "service_id": "texts", "operation": "draft_text",
                   "goal": "Write each helper's text", "input_source": "prompt:items",
                   "args": [{"name": "to", "value": "{{row:need}}"}, {"name": "body", "value": "{{row:what}} needs you"}],
                   "success_criteria": "one text per row", "action_types": ["create_draft"]}])})
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    rep = report.build(r["id"])
    assert [(t["to"], t["message"], t["sent"]) for t in rep["texts"]] == [
        ("Helper A", "item 1 needs you", False), ("Helper B", "item 2 needs you", False)]
    shown = report.as_text(rep)
    assert "Text for Helper A" in shown and "not sent" in shown and PHONE not in shown
    assert PHONE not in str(db.query("SELECT * FROM events WHERE run_id = ?", r["id"]))


def test_CL_1_1_a_labels_allowed_values_can_be_a_records_field(helpers):
    from bta.tools import classify
    agent, _ = agent_and_role()
    assert classify.allowed_values(agent.customer_id, ["records:party.skills"]) == [
        "skill four", "skill one", "skill three", "skill two"]


# --- sending (SM-1.1): a fake Twilio, fake keys --------------------------------------------------------------------

class _Twilio:
    def __init__(self, status="queued"):
        self.sent, self.status = [], status

    def post(self, url, data=None, auth=None, timeout=None):
        self.sent.append(data)
        return _Resp({"sid": "SM-test-1"})

    def get(self, url, auth=None, timeout=None):
        return _Resp({"status": self.status, "sid": "SM-test-1"})


class _Resp:
    ok, status_code, headers = True, 200, {"content-type": "application/json"}

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body

    def raise_for_status(self):
        pass


FAKE_KEYS = {"account_sid": "AC-fake", "auth_token": "fake-token-123", "from": "+15550100000"}


@pytest.fixture
def twilio(monkeypatch):
    import requests

    from bta.accounts import connected
    fake = _Twilio()
    monkeypatch.setattr(requests, "post", fake.post)
    monkeypatch.setattr(requests, "get", fake.get)
    agent, _ = agent_and_role()
    connected.connect_twilio(agent, {**FAKE_KEYS, "test_to": "+15550109999"}, "admin")
    return fake


def test_SM_1_1_while_testing_every_text_goes_to_the_test_number_marked_with_who_it_was_for(helpers, twilio):
    out = text(links="", operation="send_text")
    assert out["sent"] is True and out["test"] is True and out["to"] == "Helper A"
    [sent] = twilio.sent
    assert sent["To"] == "+15550109999" and sent["Body"].startswith("[Test: for Helper A] Place P")
    assert PHONE not in str(sent) and PHONE not in str(out)  # the recipient's own number is never used
    assert "fake-token-123" not in str(db.query("SELECT * FROM connected_accounts")) + str(out)


def test_SM_1_1_TL_1_7_a_send_is_never_repeated_and_a_failed_one_stops(helpers, twilio):
    import asyncio

    from bta.engine.llm import TokenMeter
    from bta.tools import texts
    agent, _ = agent_and_role()
    with pytest.raises(tools.ToolError, match="may already have sent"):
        asyncio.run(texts.run(agent, "send_text", {"to": "skill one", "body": "x"}, "r", TokenMeter(10 ** 9),
                              attempted=True))
    assert twilio.sent == []
    twilio.status = "failed"
    with pytest.raises(tools.ToolError, match="failed"):
        text(operation="send_text")


def test_SM_1_1_sending_needs_the_connection_and_the_keys_come_from_an_env_file(helpers, tmp_path):
    from bta.accounts import connected
    with pytest.raises(connected.NotConnected, match="texting isn't connected"):
        text(operation="send_text")
    env = tmp_path / ".env"
    env.write_text("# keys\nexport TWILIO_ACCOUNT_SID=AC-fake\nTWILIO_AUTH_TOKEN='fake-token-123'\n"
                   "TWILIO_PHONE_NUMBER=\"+15550100000\"\nOTHER=x\n")
    assert connected.env_values(str(env)) == ({**FAKE_KEYS, "api_key": "", "api_secret": "", "test_to": ""}, {
        "account_sid": "TWILIO_ACCOUNT_SID", "auth_token": "TWILIO_AUTH_TOKEN", "from": "TWILIO_PHONE_NUMBER"})
    env.write_text("SID=AC0123456789abcdef0123456789abcdef\nAUTH_KEY_SECRET=fake-token-123\nTWILIO=+1 555 010 0000\n"
                   "MY_CELL=+15550109999\n")  # unusual names: guessed from the name or the value's shape
    values, source = connected.env_values(str(env))
    assert values == {"account_sid": "AC0123456789abcdef0123456789abcdef", "auth_token": "fake-token-123",
                      "api_key": "", "api_secret": "", "from": "+1 555 010 0000", "test_to": "+15550109999"}
    assert source["test_to"] == "MY_CELL" and source["from"] == "TWILIO"
    env.write_text("HF_TOKEN=x\nTWILIO_SID=SK0123456789abcdef0123456789abcdef\nTWILIO_CLIENT_SECRET=s\n")
    values, _ = connected.env_values(str(env))  # an API key pair; another service's token is never taken
    assert (values["api_key"], values["api_secret"], values["auth_token"]) == ("SK0123456789abcdef0123456789abcdef", "s", "")
    assert connected.twilio_missing(values) == ["account_sid", "from", "test_to"]


def test_TE_2_1_the_planner_is_offered_only_operations_the_agent_can_use_now(helpers, monkeypatch):
    from bta.engine.orchestrator import _usable_services
    agent, role = agent_and_role()
    monkeypatch.setitem(role.action_rules, "send", "allowed")
    assert list(_usable_services(role, agent.customer_id)["texts"].operations) == ["draft_text"]  # not connected yet
    import requests
    fake = _Twilio()
    monkeypatch.setattr(requests, "get", fake.get)
    from bta.accounts import connected
    connected.connect_twilio(agent, {**FAKE_KEYS, "test_to": "+15550109999"}, "admin")
    assert list(_usable_services(role, agent.customer_id)["texts"].operations) == ["draft_text", "send_text"]
    monkeypatch.setitem(role.action_rules, "send", "forbidden")
    assert list(_usable_services(role, agent.customer_id)["texts"].operations) == ["draft_text"]
