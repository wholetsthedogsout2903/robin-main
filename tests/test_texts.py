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


def text(**args):
    agent, _ = agent_and_role()
    return tools.run(agent, "texts", "draft_text", {"to": "skill one", "body": "Place P, item 1: it's broken.", **args},
                     "run1")


def test_SM_1_6_a_text_is_written_not_sent_and_its_number_is_masked(helpers):
    out = text(links="https://example.test/photo1 https://example.test/photo2")
    assert out["to"] == "Helper A" and out["sent"] is False and "Not sent" in out["next"]
    assert out["message"] == "Place P, item 1: it's broken.\nhttps://example.test/photo1\nhttps://example.test/photo2"
    assert PHONE not in str(out) and out["phone"].endswith("1234")
    assert text(body="Place P  : it's broken.. ", links="")["message"] == "Place P: it's broken."  # empty values filled in
    assert text(body="Wait...")["message"] == "Wait..."


def test_SM_1_6_there_is_no_send_operation_and_writing_is_create_draft():
    p = service_profiles()["texts"]
    assert list(p.operations) == ["draft_text"] and p.operations["draft_text"].action_type == "create_draft"
    agent, _ = agent_and_role()
    with pytest.raises(tools.ToolError):
        tools.run(agent, "texts", "send_text", {"to": "skill one", "body": "x"}, None)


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
