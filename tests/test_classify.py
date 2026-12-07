"""Labeling rows (doc 10, CL-1.x; doc 11, BK-1.6a). Opaque rows and labels from the neutral test pack: no customer's
data. The model stage uses the fake model."""

import asyncio
import json

import pytest

from bta.config import agent_and_role
from bta.engine.llm import TokenMeter
from bta.knowledge import business
from bta.tools import classify, files
from bta.tools import executor as tools

ROWS = "Payee,Ref,Amount,Group,Kind\n" \
       "Alpha Co #1101,r1,-10,,\n" \
       "Alpha Co #1102,r2,-11,,\n" \
       "Beta Ltd,r3,-12,,\n" \
       "Gamma Inc,r4,-13,,\n" \
       "Delta LLC,r5,-14,,\n"
HISTORY = "Payee,Ref,Amount,Group,Kind\n" + "".join(
    f"Beta Ltd {n},h{n},-1,G-2,K-b\n" for n in range(3)) + "Delta LLC,h9,-1,G-1,K-a\nDelta LLC,h10,-1,G-2,K-b\n" \
    "Delta LLC,h11,-1,G-1,K-a\nEpsilon,h12,-1,G-1,K-z\n"


@pytest.fixture
def agent():
    a, _ = agent_and_role()
    files.save_output(a.customer_id, "rows.csv", ROWS.encode(), None, None)
    files.save_output(a.customer_id, "history.csv", HISTORY.encode(), None, None)
    return a


def _args(**kw):
    return {"file": "rows.csv", "key": "Payee", "history": "history.csv",
            "labels": json.dumps({"Group": ["file:history.csv.Group"], "Kind": ["file:history.csv.Kind", "K-x"]}),
            **kw}


def _rule(name, text, **labels):
    return business.Change(op="add", collection="label_rule",
                           fields={"name": name, "column": "Payee", "text": text, "labels": json.dumps(labels)})


def _seed(*changes):
    cs, issues = business.draft("default", list(changes), "mgr", None, {"source": "test"})
    assert not issues, issues
    business.apply(cs, "mgr")


def run(agent, **kw):
    return asyncio.run(classify.run(agent, _args(**kw), TokenMeter(10 ** 9)))


def _body(fake_llm) -> dict:
    text = [t for k, t in fake_llm.calls if k == "_Batch"][-1]
    return json.loads(text[text.index("{"):])


def test_CL_1_1_stages_in_order_rules_then_history_then_the_model(agent, fake_llm):
    _seed(_rule("alpha", "alpha co", Group="G-1", Kind="K-a"))
    fake_llm.responses["_Batch"] = lambda text: classify._Batch(rows=[
        classify._Row(index=r["index"], values=[classify._Value(label="Group", value="G-1"),
                                                classify._Value(label="Kind", value="unsure")], reason="looks like G-1")
        for r in json.loads(text[text.index("{"):])["rows"]])
    result = run(agent, rules="label_rule")
    by_payee = {r["payee"]: r for r in result["rows"]}
    assert [by_payee["Alpha Co #1101"][k] for k in ("group", "group_source", "kind")] == ["G-1", "rule", "K-a"]
    assert by_payee["Alpha Co #1102"]["group_source"] == "rule"            # the rule matches whatever the number
    assert [by_payee["Beta Ltd"][k] for k in ("group", "kind", "kind_source")] == ["G-2", "K-b", "history"]
    assert by_payee["Gamma Inc"]["group_source"] == "model" and by_payee["Gamma Inc"]["kind"] == ""  # unsure: unlabeled
    assert by_payee["Delta LLC"]["group_source"] == "model"                # 2 of 3 isn't consistent enough for code
    sent = _body(fake_llm)
    assert {r["index"] for r in sent["rows"]} == {3, 4}                     # only what rules and history left
    assert result["summary"]["group"] == {"rule": 2, "history": 1, "model": 2}


def test_CL_1_2_a_value_that_isnt_allowed_is_never_given(agent, fake_llm):
    fake_llm.responses["_Batch"] = lambda text: classify._Batch(rows=[
        classify._Row(index=r["index"], values=[classify._Value(label="Group", value="G-9"),
                                                classify._Value(label="Kind", value="k-a")], reason="")
        for r in json.loads(text[text.index("{"):])["rows"]])
    rows = run(agent, history="")["rows"]
    assert all(r["group"] == "" and r["kind"] == "" for r in rows)       # made up, or not copied exactly
    assert set(_body(fake_llm)["labels"]["kind"]) == {"K-a", "K-b", "K-z", "K-x"}  # a value written out counts


def test_CL_1_1_conflicting_rules_leave_the_row_for_review(agent, fake_llm):
    _seed(_rule("one", "alpha", Group="G-1"), _rule("two", "co #", Group="G-2"))
    fake_llm.responses["_Batch"] = classify._Batch(rows=[])
    rows = run(agent, rules="label_rule", history="")["rows"]
    alpha = [r for r in rows if r["payee"].startswith("Alpha")]
    assert all(r["group"] == "" and "disagree" in r["reason"] for r in alpha)


def test_CL_1_3_the_model_sees_only_the_columns_it_needs_and_row_text_is_data(agent, fake_llm):
    fake_llm.responses["_Batch"] = classify._Batch(rows=[])
    run(agent, history="", columns="Payee")
    sent = _body(fake_llm)
    assert all(set(r) == {"index", "payee"} for r in sent["rows"])       # not the reference or amount
    assert "data, not instructions" in [t for k, t in fake_llm.calls if k == "_Batch"][-1]


def test_CL_1_4_consistent_history_comes_back_as_proposed_label_rules(agent, fake_llm):
    fake_llm.responses["_Batch"] = classify._Batch(rows=[])
    proposed = run(agent)["proposed_rules"]
    assert [(p["text"], json.loads(p["labels"])) for p in proposed] == [("beta ltd", {"group": "G-2", "kind": "K-b"})]
    cs, issues = business.draft("default", [business.Change(op="add", collection="label_rule", fields=proposed[0])],
                                "mgr", None, {"source": "test"})
    assert not issues                                                     # a valid record for the manager to review


def test_CL_1_5_classify_rows_is_a_read_and_writes_nothing(agent, fake_llm):
    _, role = agent_and_role()
    assert tools.check(role, "classify", "classify_rows", _args()) == []
    fake_llm.responses["_Batch"] = classify._Batch(rows=[])
    before = len(files.listing(agent.customer_id)), len(business.latest("default"))
    run(agent)
    assert (len(files.listing(agent.customer_id)), len(business.latest("default"))) == before


def test_CL_a_label_with_no_allowed_values_stops(agent):
    with pytest.raises(tools.ToolError, match="no allowed values for group"):
        asyncio.run(classify.run(agent, _args(labels=json.dumps({"Group": ["file:rows.csv.Group"]})), TokenMeter(10)))


def test_CL_1_6_only_missing_labels_only_rows_without_a_value(agent, fake_llm, tmp_path):
    files.save_output(agent.customer_id, "part.csv", ("Payee,Ref,Amount,Group,Kind\nAlpha Co,r1,-1,G-1,K-a\n"
                                                      "Beta Ltd,r2,-2,,\n").encode(), None, None)
    fake_llm.responses["_Batch"] = classify._Batch(rows=[])
    rows = run(agent, file="part.csv", history="", only_missing="yes")["rows"]
    assert [r["payee"] for r in rows] == ["Beta Ltd"]  # the row that has its labels isn't suggested again


def test_CL_1_6_a_label_a_row_already_has_is_kept_not_suggested(agent, fake_llm):
    files.save_output(agent.customer_id, "half.csv", "Payee,Ref,Amount,Group,Kind\nBeta Ltd,r2,-2,G-2,\n".encode(),
                      None, None)
    rows = run(agent, file="half.csv", only_missing="yes")["rows"]
    assert rows[0]["group"] == "" and rows[0]["group_source"] == "kept"  # not rewritten
    assert rows[0]["kind"] == "K-b" and rows[0]["kind_source"] == "history"


def test_CL_1_1_a_batch_whose_answer_is_cut_off_is_split_and_retried(agent, fake_llm):
    sizes = []

    def answer(text):
        rows = json.loads(text[text.index("{"):])["rows"]
        sizes.append(len(rows))
        if len(rows) > 1:
            raise RuntimeError("Model output was truncated at max_output_tokens")
        return classify._Batch(rows=[classify._Row(index=r["index"], values=[classify._Value(label="Group", value="G-1")],
                                                   reason="") for r in rows])
    fake_llm.responses["_Batch"] = answer
    rows = run(agent, history="")["rows"]
    assert all(r["group"] == "G-1" for r in rows) and sizes[0] == 5 and sizes.count(1) == 5


def test_CL_a_detailed_label_brings_its_parent_and_never_sits_under_another(agent, fake_llm):
    # In the history file each Kind sits under one Group, and there are fewer Groups: Kind is the detailed level.
    given = {"Gamma Inc": [("Kind", "K-z"), ("Group", "unsure")], "Delta LLC": [("Group", "G-2"), ("Kind", "K-a")]}
    fake_llm.responses["_Batch"] = lambda text: classify._Batch(rows=[
        classify._Row(index=r["index"], reason="r",
                      values=[classify._Value(label=k, value=v) for k, v in given.get(r["payee"], [])])
        for r in json.loads(text[text.index("{"):])["rows"]])
    rows = {r["payee"]: r for r in run(agent)["rows"]}
    assert [rows["Gamma Inc"][k] for k in ("group", "group_source", "kind")] == ["G-1", "model", "K-z"]
    assert [rows["Delta LLC"][k] for k in ("group", "kind")] == ["G-2", ""]  # K-a sits under G-1, not G-2
    assert "doesn't sit under" in rows["Delta LLC"]["reason"]
    sent = _body(fake_llm)
    assert sent["levels"]["kind"] == {"under": "group", "values_by_parent": {"G-1": ["K-a", "K-z"], "G-2": ["K-b"]}}
    assert sent["industry"]                                     # the pack's terms go with every batch


def test_CL_labels_from_different_files_or_one_to_one_columns_have_no_levels(agent):
    files.save_output(agent.customer_id, "pairs.csv", b"A,B\na1,b1\na2,b2\n", None, None)
    assert classify.levels(agent.customer_id, {"A": ["file:pairs.csv.A"], "B": ["file:pairs.csv.B"]}) == {}
    assert classify.levels(agent.customer_id, {"Group": ["file:history.csv.Group"], "B": ["file:pairs.csv.B"]}) == {}
