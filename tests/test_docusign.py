"""Signing boxes (PDF-1.9) and DocuSign operations (doc 10 CA-1.9, DS-1.x), against a fake DocuSign API."""

import asyncio
import base64
import io
import json
import time

import pytest
from pypdf import PdfReader

from bta import db
from bta.accounts import connected, credentials
from bta.config import agent_and_role, service_profiles
from bta.engine import orchestrator, questions
from bta.engine.planner import Conflicts, Plan
from bta.tools import docusign, files
from bta.tools import executor as tools
from tests.test_pdf import make_pdf, op

BOXES = [{"name": "Party A signature", "type": "signature", "page": 1, "position": [100, 100, 250, 130]},
         {"name": "Party A date signed", "type": "signature", "page": 1, "position": [300, 100, 400, 120]},
         {"name": "Party B signature", "type": "signature", "page": 1, "position": [100, 50, 250, 80]}]
FIELD = {"name": "Amount", "type": "text", "page": 1, "position": [100, 700, 300, 720]}
SIGNERS = {"Party A": {"name": "Person A", "email": "a@example.test"},
           "Party B": {"name": "Person B", "email": "b@example.test"}}


@pytest.fixture
def store(tmp_path):
    agent, _ = agent_and_role()
    files.add(agent.customer_id, make_pdf(tmp_path / "form.pdf", "Form A"), None, "admin")
    return agent


class FakeResponse:
    def __init__(self, status, body=None, content=b""):
        self.status_code, self._body, self.ok, self.content = status, body or {}, 200 <= status < 300, content

    def json(self):
        return self._body


class FakeDocuSign:
    """Envelopes in memory, answering the few calls the operations make."""

    def __init__(self):
        self.envelopes: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []

    def request(self, method, url, params=None, json=None, timeout=None):
        self.calls.append((method, url))
        path = url.split("/accounts/acct")[1]
        if method == "POST" and path == "/envelopes":
            eid = f"env-{len(self.envelopes) + 1}"
            self.envelopes[eid] = {"envelopeId": eid, "emailSubject": json["emailSubject"], "status": json["status"],
                                   "recipients": json["recipients"], "documents": json["documents"]}
            return FakeResponse(201, {"envelopeId": eid, "status": json["status"]})
        if method == "GET" and path == "/envelopes":
            found = [e for e in self.envelopes.values() if params["search_text"] in e["emailSubject"]]
            return FakeResponse(200, {"envelopes": found} if found else {})
        if method == "GET" and path.endswith("/documents/combined"):
            return FakeResponse(200, content=b"%PDF-signed")
        if method == "GET" and path.startswith("/envelopes/"):
            e = self.envelopes.get(path.split("/")[2])
            return FakeResponse(200, e) if e else FakeResponse(404, {"errorCode": "ENVELOPE_DOES_NOT_EXIST"})
        return FakeResponse(400)


@pytest.fixture
def ds(monkeypatch):
    fake = FakeDocuSign()

    def session(agent, run_id):
        credentials.connected_token(agent.id, agent.customer_id, "docusign", run_id)  # audited, like the real one
        return fake, "https://demo.example.test/restapi/v2.1/accounts/acct"
    monkeypatch.setattr(connected, "docusign_session", session)
    return fake


def ds_op(agent, name, **args):
    return tools.run(agent, "docusign", name,
                     {k: (json.dumps(v) if not isinstance(v, str) else v) for k, v in args.items()}, "run1")


def signing_file(agent) -> str:
    """A filled file with signing boxes, as a run would make it."""
    template = op(agent, "add_fields", file="form.pdf", fields=[FIELD] + BOXES)["file"]
    return op(agent, "fill_fields", file=template, values={"Amount": "12.50"})["file"]


# --- PDF-1.9: signing boxes ---------------------------------------------------------------------------------------

def test_PDF_1_9_signing_boxes_are_named_by_signer_and_kind(store):
    out = op(store, "add_fields", file="form.pdf", fields=BOXES)
    assert [(f["type"], f["signer"], f["kind"]) for f in out["fields"]] == [
        ("signature", "Party A", "signature"), ("signature", "Party A", "date signed"),
        ("signature", "Party B", "signature")]
    with pytest.raises(tools.ToolError, match="signing box 'Somewhere'"):
        op(store, "add_fields", file="form.pdf", fields=[{**BOXES[0], "name": "Somewhere"}])


def test_PDF_1_9_PDF_1_2a_signing_boxes_are_never_filled_and_need_no_value(store):
    template = op(store, "add_fields", file="form.pdf", fields=[FIELD] + BOXES)["file"]
    filled = op(store, "fill_fields", file=template, values={"Amount": "1.00"})  # boxes need no value
    assert filled["left_blank"] == []
    with pytest.raises(tools.ToolError, match="is a signing box"):
        op(store, "fill_fields", file=template, values={"Amount": "1.00", "Party A signature": "x"})


def test_PDF_1_9_PDF_1_8_copy_fields_copies_signing_boxes(store, tmp_path):
    template = op(store, "add_fields", file="form.pdf", fields=[FIELD] + BOXES)["file"]
    files.add(store.customer_id, make_pdf(tmp_path / "copy.pdf", "Form A"), None, "admin")
    out = op(store, "copy_fields", file="copy.pdf", fields_from=template)
    assert sorted(f["name"] for f in out["fields"] if f["type"] == "signature") == sorted(b["name"] for b in BOXES)


def test_DS_1_3_the_signed_document_is_flattened_and_boxes_are_measured_from_the_top(store):
    from bta.tools import pdf
    f = files.resolve(store.customer_id, signing_file(store))
    data, boxes = pdf.for_signing(PdfReader(io.BytesIO(files.read(f))))
    flat = PdfReader(io.BytesIO(data))
    assert flat.get_fields() is None  # no form fields left
    assert "12.50" in flat.pages[0].extract_text()  # the filled value is part of the page
    first = next(b for b in boxes if b["kind"] == "signature" and b["signer"] == "Party A")
    assert (first["page"], first["x"], first["y"], first["width"]) == (1, 100, 792 - 130, 150)


# --- DS-1.x: the operations ---------------------------------------------------------------------------------------

def test_DS_1_1_there_is_no_send_operation():
    p = service_profiles()["docusign"]
    assert {o.action_type for o in p.operations.values()} <= {"read", "create_draft"}
    assert not [name for name in p.operations if "send" in name]


def test_DS_1_2_DS_1_4_a_draft_envelope_with_every_signer_read_back(store, ds):
    out = ds_op(store, "create_draft_envelope", file=signing_file(store), subject="Agreement X", signers=SIGNERS)
    assert out["status"] == "created" and sorted(s["role"] for s in out["signers"]) == ["Party A", "Party B"]
    sent = ds.envelopes[out["envelope"]]
    a = next(s for s in sent["recipients"]["signers"] if s["roleName"] == "Party A")
    assert set(a["tabs"]) == {"signHereTabs", "dateSignedTabs"}
    doc = PdfReader(io.BytesIO(base64.b64decode(sent["documents"][0]["documentBase64"])))
    assert doc.get_fields() is None  # DS-1.3: flattened, no signing boxes left as fields
    with pytest.raises(tools.ToolError, match="already exists"):  # TL-1.7: never a second draft
        ds_op(store, "create_draft_envelope", file=signing_file(store), subject="Agreement X", signers=SIGNERS)


def test_DS_1_2_every_role_needs_exactly_one_signer(store, ds):
    f = signing_file(store)
    with pytest.raises(tools.ToolError, match="no signer for 'Party B'"):
        ds_op(store, "create_draft_envelope", file=f, subject="S", signers={"Party A": SIGNERS["Party A"]})
    with pytest.raises(tools.ToolError, match="'Party C' has no signing box"):
        ds_op(store, "create_draft_envelope", file=f, subject="S",
              signers={**SIGNERS, "Party C": {"name": "C", "email": "c@example.test"}})
    with pytest.raises(tools.ToolError, match="needs a name and an email"):
        ds_op(store, "create_draft_envelope", file=f, subject="S",
              signers={**SIGNERS, "Party B": {"name": "B", "email": "not an email"}})
    with pytest.raises(tools.ToolError, match="no signing boxes"):
        ds_op(store, "create_draft_envelope", file="form.pdf", subject="S", signers=SIGNERS)
    assert not ds.envelopes  # nothing was created


def test_DS_1_5_only_a_completed_envelope_is_downloaded_into_a_new_file(store, ds):
    out = ds_op(store, "create_draft_envelope", file=signing_file(store), subject="Agreement Y", signers=SIGNERS)
    with pytest.raises(tools.ToolError, match="not completed"):
        ds_op(store, "download_completed", envelope=out["envelope"])
    ds.envelopes[out["envelope"]]["status"] = "completed"
    found = ds_op(store, "find_envelopes", text="Agreement Y")["envelopes"]
    assert [e["status"] for e in found] == ["completed"]
    got = ds_op(store, "download_completed", envelope=out["envelope"])
    stored = files.resolve(store.customer_id, got["file"])
    assert files.read(stored) == b"%PDF-signed" and stored["origin"]["envelope_id"] == out["envelope"]


def test_DS_1_2_TE_2_3a_a_signer_with_no_email_is_a_question_before_running(store, ds, fake_llm):
    template = op(store, "add_fields", file="form.pdf", fields=BOXES)["file"]
    fake_llm.responses.update({"Conflicts": Conflicts(conflicts=[]), "Plan": Plan(status="ok", subtasks=[
        {"kind": "tool", "site_id": None, "service_id": "docusign", "operation": "create_draft_envelope",
         "goal": "Draft", "success_criteria": "drafted",
         "args": [{"name": "file", "value": template}, {"name": "subject", "value": "S"},
                  {"name": "signers", "value": json.dumps({"Party A": SIGNERS["Party A"]})}]}])})
    run_id = orchestrator.submit("test", "alice")
    asyncio.run(orchestrator.execute(run_id))
    assert db.get_run(run_id)["status"] == "waiting_for_answer"
    asked = [q["text"] for q in questions.pending(run_id)["items"]]
    assert any("'Party B'" in q for q in asked) and not any("'Party A'" in q for q in asked), asked
    assert not ds.envelopes  # nothing ran


# --- CA-1.9: the connected account --------------------------------------------------------------------------------

def test_CA_1_9_CA_1_5_an_expired_token_is_refreshed_and_a_refused_one_marks_the_account_failing(monkeypatch):
    agent, _ = agent_and_role()
    credentials.save_connected_token(agent.id, agent.customer_id, "docusign", {
        "access_token": "old", "refresh_token": "r", "expires_at": time.time() - 10, "account_id": "acct",
        "base_uri": "https://demo.example.test"}, "admin")
    connected._save_row(agent.customer_id, "docusign", "someone (Acct)", connected.DOCUSIGN_SCOPES)
    monkeypatch.setattr(connected, "_docusign_token",
                        lambda form: {"access_token": "new", "refresh_token": "r2", "expires_at": time.time() + 3600})
    session, base = connected.docusign_session(agent, None)
    assert session.headers["Authorization"] == "Bearer new" and base.endswith("/accounts/acct")
    assert credentials.connected_token(agent.id, agent.customer_id, "docusign", None)["refresh_token"] == "r2"

    credentials.save_connected_token(agent.id, agent.customer_id, "docusign", {
        "access_token": "x", "refresh_token": "r", "expires_at": time.time() - 10, "account_id": "acct",
        "base_uri": "https://demo.example.test"}, "admin")

    def refused(form):
        raise connected.NotConnected("refused")
    monkeypatch.setattr(connected, "_docusign_token", refused)
    with pytest.raises(connected.NotConnected, match="connect it again"):
        connected.docusign_session(agent, None)
    assert connected.account(agent.customer_id, "docusign")["status"] == "failing"
