"""Facts about people (BK-1.5a), onboarding (BK-6.1 to BK-6.5) and one value per question (TE-2.3a).

Everything uses the neutral test pack (tests/fixtures/neutral_pack.yaml) and opaque values: no customer's data.
"""

import asyncio
import json

import pytest

from bta import db
from bta.engine import orchestrator, planner, questions
from bta.engine.orchestrator import ChangeMapping
from bta.engine.planner import Conflicts, Plan
from bta.knowledge import business, onboarding
from bta.safety.sensitive import find_personal_ids
from tests.test_business import CUSTOMER, change, run, seed
from tests.test_tools import SHEET_URL, FakeResponse, FakeSession, google  # noqa: F401  (google is a fixture)


@pytest.fixture
def llm(fake_llm):
    fake_llm.responses["Conflicts"] = Conflicts(conflicts=[])
    return fake_llm


def mapping(*changes) -> ChangeMapping:
    """A model's mapping of the given changes, in the name/value shape it returns them in."""
    return ChangeMapping(changes=[{**c.model_dump(exclude={"fields", "external_ids"}),
                                   "fields": [{"name": k, "value": v} for k, v in c.fields.items()]} for c in changes])


# --- BK-1.5a: facts about people ----------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["DL# X123-456-789", "Passport: AB1234567", "acct 0012345678", "routing 072000326",
                                   "DOB 01/02/1990", "123-45-6789", "123456789012"])
def test_BK_1_5a_personal_identifiers_are_found(value):
    assert find_personal_ids(value)


@pytest.mark.parametrize("value", ["1 Road, Suite 5, Town 00000", "(000) 555-0100", "0005550100", "a@example.test",
                                   "12.50", "Up to 30 a month"])
def test_BK_1_5a_ordinary_contact_details_and_terms_are_not(value):
    assert find_personal_ids(value) == []


def test_BK_1_5a_people_records_reject_ids_but_other_records_dont():
    seed(change("add", "place", name="P"), change("add", "item", place="P", label="x", state="active"))
    _, issues = business.check_changes(CUSTOMER, [change("add", "party", name="A", email="DOB 01/02/1990"),
                                                  change("add", "note", title="N", text="acct 0012345678")])
    assert [(i.item, i.kind) for i in issues] == [(0, "personal"), (1, "personal")]
    assert "DOB" not in json.dumps([i.message for i in issues])  # the value is never echoed
    _, issues = business.check_changes(CUSTOMER, [change("add", "place", name="Q", address="acct 0012345678")])
    assert issues == []  # only collections the pack marks as holding facts about people


def test_BK_1_5a_a_bulk_import_leaves_out_the_identifier_and_keeps_the_record():
    cs_id, issues = business.draft_valid(CUSTOMER, [change("add", "party", name="A", email="Passport: AB1234567")],
                                         "mgr", None, {})
    assert [i.kind for i in issues] == ["personal"]
    [item] = business.change_set(cs_id)["items"]
    assert item["after"] == {"name": "A"}


def test_BK_1_2_a_links_field_holds_several_records_by_name():
    seed(change("add", "place", name="P"), change("add", "item", place="P", label="x", state="active"),
         change("add", "party", name="A, Co"), change("add", "party", name="B"))
    [agreement] = seed(change("add", "agreement", item="P / x", start="s1", parties="A, Co; B"))
    rec = business.get(agreement)
    assert len(rec["fields"]["parties"]) == 2 and all(p in business.by_id(business.latest(CUSTOMER))
                                                      for p in rec["fields"]["parties"])
    index = business.by_id(business.latest(CUSTOMER))
    assert business.shown_fields(rec, index)["parties"] == "A, Co; B"
    _, issues = business.check_changes(CUSTOMER, [change("add", "agreement", item="P / x", start="s2", parties="Nobody")])
    assert [i.kind for i in issues] == ["not_found"]


# --- BK-6.1, BK-6.3, BK-6.4: the checklist ------------------------------------------------------------------------

def test_BK_6_1_BK_6_4_gaps_are_listed_per_group_record():
    seed(change("add", "place", name="P"), change("add", "place", name="Q"),
         change("add", "item", place="P", label="x", state="active", size="1"),
         change("add", "item", place="P", label="y", state="idle"))
    by_group = {g["group"]: g for g in onboarding.completeness(CUSTOMER)}
    p = by_group["P"]
    assert p["summary"] == "owner missing; Items 0 of 2 complete; Agreements 0 of 1 complete"
    assert sorted((x.record, x.field or x.child) for x in p["gaps"]) == [
        ("P", "owner"), ("P / x", "agreement"), ("P / y", "size")]  # an idle item needs no agreement
    q = by_group["Q"]
    assert {(x.field or x.child) for x in q["gaps"]} == {"owner", "item"}  # a place needs at least one item


def test_BK_6_4_the_planner_sees_what_each_record_lacks():
    seed(change("add", "place", name="P"), change("add", "item", place="P", label="x", state="idle", size="1"))
    records = business.latest(CUSTOMER)
    index = business.planner_index(records, ["place", "item"])
    shown = {r["name"]: r.get("missing") for r in index["records"]}
    assert shown == {"P": ["owner"], "P / x": None}
    assert "never plan around it" in planner.SYSTEM


def test_BK_2_1a_the_planner_sees_links_by_name_and_which_fields_have_values():
    seed(change("add", "party", name="A"), change("add", "place", name="P", owner="A", address="hidden"))
    index = business.planner_index(business.latest(CUSTOMER), ["place", "party"])
    [p] = [r for r in index["records"] if r["name"] == "P"]
    assert p["fields"] == {"owner": "A"}  # the link, by name; other values stay hidden
    assert sorted(p["has"]) == ["address", "name", "owner"] and "hidden" not in json.dumps(index)


def test_BK_6_3_answers_become_one_change_set_applied_for_the_manager():
    seed(change("add", "place", name="P"), change("add", "party", name="A"),
         change("add", "item", place="P", label="x", state="active", size="1"))
    records = business.latest(CUSTOMER)
    gaps = {x.field or x.child: x for x in onboarding.gaps(records)}
    changes = onboarding.answers_to_changes({
        gaps["owner"].key: "A",
        f"{gaps['agreement'].key}:start": "s1", f"{gaps['agreement'].key}:amount": "12.50",
        f"{gaps['agreement'].key}:parties": "A", "field:nope:owner": "ignored", gaps["owner"].key + "x": ""}, records)
    assert [(c.op, c.collection) for c in changes] == [("update", "place"), ("add", "agreement")]
    seed(*changes)
    assert all(g["complete"] for g in onboarding.completeness(CUSTOMER))


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from bta.web.app import app
    with TestClient(app) as c:
        yield c


def login(client, user):
    client.cookies.clear()
    client.post("/login", data={"user_id": user, "password": f"dev-{user}"}, follow_redirects=False)


def test_BK_6_3_the_onboarding_view_saves_answers_by_who_may_decide(client):
    seed(change("add", "place", name="P"), change("add", "party", name="A"),
         change("add", "item", place="P", label="x", state="idle", size="1"))
    key = next(x.key for x in onboarding.gaps(business.latest(CUSTOMER)) if x.field == "owner")
    login(client, "alice")
    page = client.get("/knowledge/onboarding").text
    assert "<h3>P " in page and "owner missing" in page and f'name="{key}"' in page and "Run import" not in page  # only the manager
    client.post("/knowledge/onboarding/answers", data={key: "A"})
    [cs] = business.change_sets(CUSTOMER, "waiting_for_review")  # a member's answers wait for the manager
    business.reject(cs["id"], "mgr")
    login(client, "mgr")
    assert "Run import" in client.get("/knowledge/onboarding").text
    r = client.post("/knowledge/onboarding/answers", data={key: "A"}, follow_redirects=False)
    assert "Saved" in r.headers["location"]
    assert onboarding.gaps(business.latest(CUSTOMER)) == []


# --- BK-6.2: imports ----------------------------------------------------------------------------------------------

def sheet_subtask(propose: list[str], range_: str) -> dict:
    return {"kind": "tool", "site_id": None, "service_id": "google_sheets", "operation": "read_range",
            "goal": "Read the source", "success_criteria": "read", "propose_records": propose,
            "args": [{"name": "spreadsheet", "value": SHEET_URL}, {"name": "range", "value": range_}]}


def test_BK_6_2_BK_6_5_a_model_returns_changes_with_named_fields_not_a_free_form_object():
    """Structured output leaves a free-form object empty, so every field a model fills has a fixed shape."""
    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" not in node:
                yield node
            for v in node.values():
                yield from objects(v)
        elif isinstance(node, list):
            for v in node:
                yield from objects(v)
    assert not list(objects(ChangeMapping.model_json_schema()))
    m = mapping(business.Change(op="add", collection="party", fields={"name": "A", "email": "a@example.test"}))
    assert m.as_changes()[0].fields == {"name": "A", "email": "a@example.test"}


def test_BK_6_2_an_import_run_proposes_one_change_set_across_its_subtasks(llm, google):
    seed(change("add", "place", name="P", address="1 Road"))
    llm.responses["Plan"] = Plan(status="ok", subtasks=[sheet_subtask(["place"], "S!A1:B3"),
                                                        sheet_subtask(["item", "party"], "S!D1:E3")])
    llm.responses["ChangeMapping"] = [
        mapping(business.Change(op="add", collection="place", fields={"name": "P", "address": "1 Road North"}),
                business.Change(op="add", collection="place", fields={"name": "Q"})),
        mapping(business.Change(op="add", collection="item", fields={"place": "Q", "label": "x", "state": "active"}),
                business.Change(op="add", collection="party", fields={"name": "A", "email": "DOB 01/02/1990"}),
                business.Change(op="add", collection="rule", fields={"name": "not proposable here"}))]
    google.append(FakeSession([FakeResponse(200, {"values": [["Name"], ["P"], ["Q"]]}),
                               FakeResponse(200, {"values": [["Item"], ["x"]]})]))
    r = run(user="mgr")
    assert r["status"] == "completed", r["stop_detail"]
    [cs] = business.change_sets(CUSTOMER, "waiting_for_review")  # one import, reviewed by the manager (BK-3.1)
    assert [(it["op"], it["collection"], it["name"]) for it in cs["items"]] == [
        ("add", "party", "A"), ("update", "place", "P"), ("add", "place", "Q"), ("add", "item", "Q / x")]
    assert next(it for it in cs["items"] if it["collection"] == "party")["after"] == {"name": "A"}  # BK-1.5a
    assert any("date of birth" in m for m in r["report"]["proposal_issues"])  # listed in the report, not the value
    assert "01/02/1990" not in json.dumps(r["report"])
    business.apply(cs["id"], "mgr")  # links to records added earlier in the same set resolve
    assert {business.name(x, business.by_id(business.latest(CUSTOMER))) for x in business.latest(CUSTOMER)} >= {"Q / x"}


# --- BK-6.5 and TE-2.3a: answers are remembered, one value per question ------------------------------------------

def vague():
    return Plan(status="needs_info", questions=[{"text": "Who owns P?", "resolves": "owner of P"}])


def answered_run(llm, user: str, answerer: str, remembered: ChangeMapping) -> dict:
    llm.responses["Plan"] = [vague(), Plan(status="needs_info", questions=[])]
    llm.responses["ChangeMapping"] = remembered
    run_id = orchestrator.submit("test prompt", user)
    asyncio.run(orchestrator.execute(run_id))
    questions.answer(run_id, answerer, ["A owns it"])
    asyncio.run(orchestrator.execute(run_id))
    return db.get_run(run_id)


@pytest.fixture
def place_and_party():
    seed(change("add", "place", name="P"), change("add", "party", name="A"))


def test_BK_6_5_the_managers_answer_with_a_long_term_fact_is_kept(llm, place_and_party):
    r = answered_run(llm, "mgr", "mgr", mapping(business.Change(op="update", collection="place", record="P",
                                                                fields={"owner": "A"})))
    [cs_id] = r["flags"]["change_sets"]
    assert business.change_set(cs_id)["status"] == "applied"
    index = business.by_id(business.latest(CUSTOMER))
    assert business.shown_fields(business.resolve("P", business.latest(CUSTOMER), "place")[0], index)["owner"] == "A"
    assert any("Who owns P?" in text for _, text in llm.calls if "long-term facts" in text)


def test_BK_6_5_another_users_answer_waits_for_review_and_task_only_answers_keep_nothing(llm, place_and_party):
    r = answered_run(llm, "alice", "alice", mapping(business.Change(op="update", collection="place", record="P",
                                                                    fields={"owner": "A"})))
    [cs_id] = r["flags"]["change_sets"]
    assert business.change_set(cs_id)["status"] == "waiting_for_review"
    db.execute("DELETE FROM change_sets")
    r = answered_run(llm, "mgr", "mgr", mapping())
    assert not r["flags"].get("change_sets") and r["flags"]["remembered_rounds"] == [1]


def test_BK_6_5_a_bad_value_is_left_out_and_the_rest_of_the_answer_is_kept(llm, place_and_party):
    seed(change("add", "item", place="P", label="x", state="active"))
    r = answered_run(llm, "mgr", "mgr", mapping(business.Change(op="update", collection="item", record="P / x",
                                                                fields={"state": "not an option", "size": "3"})))
    [cs_id] = r["flags"]["change_sets"]
    [item] = business.change_set(cs_id)["items"]
    assert item["after"]["size"] == "3" and item["after"]["state"] == "active"
    events = db.query("SELECT detail FROM events WHERE run_id = ? AND type = 'proposal'", r["id"])
    assert any("isn't one of the options for 'state'" in e["detail"] for e in events)


def test_BK_6_5_the_answer_mapper_sees_each_choice_fields_options(llm, place_and_party):
    seed(change("add", "item", place="P", label="x", state="active"))
    answered_run(llm, "mgr", "mgr", mapping())
    [text] = [text for _, text in llm.calls if "long-term facts" in text]
    assert "choice (active, idle)" in text


def test_TE_2_3a_each_question_asks_for_one_value():
    assert "exactly one value" in planner.SYSTEM and "Never bundle" in planner.SYSTEM


def test_PDF_1_2a_a_field_without_a_value_is_asked_for_not_left_blank():
    assert "Never leave a field blank because you don't have its value" in planner.SYSTEM
    assert "write each part into the argument directly" in planner.SYSTEM


def test_BK_6_2_the_manager_starts_an_import_from_the_onboarding_view(client, monkeypatch):
    started = []

    async def fake_execute(run_id):
        started.append(run_id)
    monkeypatch.setattr(orchestrator, "execute", fake_execute)
    login(client, "alice")
    assert client.post("/knowledge/onboarding/import/0", follow_redirects=False).status_code == 403
    login(client, "mgr")
    r = client.post("/knowledge/onboarding/import/0", follow_redirects=False)
    assert r.status_code == 303 and started == [r.headers["location"].split("/")[2]]
    assert db.get_run(started[0])["prompt"].startswith("From the portal")
