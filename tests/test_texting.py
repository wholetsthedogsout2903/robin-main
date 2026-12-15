"""The conversation with the team by text (doc 09 CV-1, SM-1), through a fake texts backend, and the Messages backend
read from a made-up copy of its database. Neutral, made-up numbers and texts only; no coordinator model runs."""

import re
import sqlite3
import time

import pytest

from bta import db
from bta.accounts import imessage, texting
from bta.config import agent_and_role
from bta.coordinator import loop

OWN = "+15550100001"       # the number signed in to Messages: the owner texts it from their phone
OTHER = "+15550100002"     # a member's other phone
STRANGER = "+15550100009"


class FakeTexts:
    """SM-1.4: the texts backend for tests: an inbox to fill and the texts sent."""

    def __init__(self):
        self.inbox: list[imessage.Text] = []
        self.sent: list[tuple[str, str]] = []

    def check(self) -> str:
        return "the fake backend"

    def send(self, number: str, text: str) -> None:
        self.sent.append((number, text))
        self.inbox.append(imessage.Text(f"out{len(self.sent)}", number, time.time(), text, "iMessage", True))

    def receive(self, number: str, text: str, from_me: bool = False, at: float | None = None) -> None:
        self.inbox.append(imessage.Text(f"in{len(self.inbox)}", number, at or time.time(), text, "iMessage", from_me))

    def fetch(self, numbers, since, own=frozenset(), path=None):
        return [t for t in self.inbox if t.sender in numbers and t.received > since and (not t.from_me or t.sender in own)]


@pytest.fixture
def phone(monkeypatch):
    """The owner's own number connected and confirmed as the manager's; runs started and ended by fakes."""
    fake = FakeTexts()
    agent, _ = agent_and_role()
    user = agent.manager_id
    texting.connect(OWN, fake)
    texting.ask_to_confirm(user, OWN, fake)
    code = re.search(r"\b(\d{6})\b", fake.sent[-1][1]).group(1)
    fake.receive(OWN, code, from_me=True)
    texting.poll(fake)
    assert texting.member_by_number(OWN) == user
    fake.sent.clear()

    started, answered, outcomes = [], [], []

    def submit(text, user_id, hold_writes=False):
        run_id = db.create_run(agent.id, user_id, text)
        started.append((run_id, text))
        return run_id

    async def execute(run_id):
        rep = outcomes.pop(0)
        if rep.get("status") == "waiting_for_answer":
            db.update("runs", {"id": run_id}, status="waiting_for_answer")
            db.execute("INSERT INTO questions (run_id, round, items, asked_at) VALUES (?, 1, ?, ?)", run_id,
                       [{"text": q} for q in rep["questions"]], db.now())
        else:
            db.update("runs", {"id": run_id}, status="completed", report=rep)
        return rep

    def answer(run_id, answers, user_id=None):
        answered.append((run_id, answers))
        db.execute("UPDATE questions SET answers = ? WHERE run_id = ?", answers, run_id)
        db.update("runs", {"id": run_id}, status="queued")

    monkeypatch.setattr(loop, "submit", submit)
    monkeypatch.setattr(loop, "execute", execute)
    monkeypatch.setattr(loop, "answer", answer)
    return {"fake": fake, "user": user, "started": started, "answered": answered, "outcomes": outcomes}


def bodies(fake) -> list[str]:
    return [b for _, b in fake.sent]


# --- the Messages backend, on a made-up copy of its database ------------------------------------------------------

def _chat_db(path, rows):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT)")
    c.execute("CREATE TABLE message (ROWID INTEGER PRIMARY KEY, guid TEXT, text TEXT, attributedBody BLOB, date INTEGER, "
              "is_from_me INTEGER, service TEXT, handle_id INTEGER)")
    handles = {}
    for i, (number, text, blob, at, from_me) in enumerate(rows):
        hid = handles.setdefault(number, len(handles) + 1)
        c.execute("INSERT OR IGNORE INTO handle VALUES (?, ?)", (hid, number))
        c.execute("INSERT INTO message (guid, text, attributedBody, date, is_from_me, service, handle_id) VALUES "
                  "(?, ?, ?, ?, ?, 'iMessage', ?)", (f"g{i}", text, blob,
                                                    int((at - imessage.APPLE_EPOCH) * imessage.NANO), from_me, hid))
    c.commit()
    c.close()


def _archived(text: str) -> bytes:
    raw = text.encode()
    return b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84\x08NSObject" \
           b"\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + bytes([len(raw)]) + raw + b"\x86\x84"


def test_SM_1_4_CH_2_1_messages_are_read_only_from_the_numbers_asked_for(tmp_path):
    now = time.time()
    path = tmp_path / "chat.db"
    _chat_db(path, [
        (OWN, "task one", None, now - 30, 1),                  # the owner texting themselves: theirs
        (OTHER, None, _archived("task two"), now - 20, 0),      # newer macOS keeps only the archived text
        (OTHER, "my own reply to them", None, now - 15, 1),    # sent to OTHER from this Mac: not OTHER's
        (STRANGER, "not asked for", None, now - 10, 0),
        (OTHER, "too old", None, now - 7200, 0),
    ])
    got = imessage.fetch({OWN, OTHER}, now - 3600, {OWN}, path)
    assert [(t.sender, t.text, t.from_me) for t in got] == [(OWN, "task one", True), (OTHER, "task two", False)]
    assert imessage.normalize("(555) 010-0001") == OWN and imessage.normalize("x") == ""


def test_SM_1_4_an_unreadable_messages_database_says_how_to_allow_it(tmp_path):
    with pytest.raises(imessage.MessagesError, match="Full Disk Access"):
        imessage.check(tmp_path / "missing" / "chat.db")


# --- members' numbers (CV-1.1, SM-1.3) ----------------------------------------------------------------------------

def test_CV_1_1_a_number_is_a_members_only_once_they_text_back_its_code(phone):
    fake, user = phone["fake"], phone["user"]
    texting.ask_to_confirm(user, OTHER, fake)
    code = re.search(r"\b(\d{6})\b", fake.sent[-1][1]).group(1)
    assert fake.sent[-1][0] == OTHER and "STOP" in fake.sent[-1][1]
    fake.receive(OTHER, "000000" if code != "000000" else "111111")
    texting.poll(fake)
    assert texting.member_by_number(OTHER) is None
    fake.receive(OTHER, code)
    texting.poll(fake)
    assert texting.member_by_number(OTHER) == user
    assert "you're set" in fake.sent[-1][1]


def test_CV_1_2_strangers_are_never_read_and_the_agents_own_texts_never_read_back(phone):
    fake = phone["fake"]
    fake.receive(STRANGER, "Do something")
    texting.poll(fake)
    assert phone["started"] == [] and fake.sent == []
    assert not db.one("SELECT 1 FROM messages WHERE sender = ?", STRANGER)


def test_SM_1_3_stop_turns_texts_off_and_help_answers(phone):
    fake, user = phone["fake"], phone["user"]
    fake.receive(OWN, "HELP", from_me=True)
    texting.poll(fake)
    assert "text me a task" in fake.sent[-1][1]
    fake.receive(OWN, "Stop", from_me=True)
    texting.poll(fake)
    assert "won't get texts" in fake.sent[-1][1] and texting.number_of(user) is None
    fake.receive(OWN, "Do the task", from_me=True)
    texting.poll(fake)
    assert phone["started"] == []


def test_CV_1_4_a_texted_secret_is_dropped_unread_and_the_sender_warned(phone):
    fake = phone["fake"]
    fake.receive(OWN, "card 4111 1111 1111 1111", from_me=True)
    texting.poll(fake)
    assert phone["started"] == [] and "wasn't read or kept" in fake.sent[-1][1]


# --- tasks, questions and answers (CV-1.2, CV-1.5, CV-1.6) --------------------------------------------------------

def test_CV_1_2_CV_1_5_a_texted_task_runs_and_its_answer_is_texted_back(phone):
    fake, user = phone["fake"], phone["user"]
    phone["outcomes"].append({"objective_met": True, "answer": "Labeled 3 items."})
    fake.receive(OWN, "Label the new items", from_me=True)
    runs = texting.poll(fake)
    assert [t for _, t in phone["started"]] == ["Label the new items"] and runs == [phone["started"][0][0]]
    assert "on it." in bodies(fake)[0] and bodies(fake)[0].startswith(texting._prefix(texting._agent()))
    assert "Done. Labeled 3 items." in bodies(fake)[1] and f"/runs/{runs[0]}" in bodies(fake)[1]
    logged = db.query("SELECT kind, subject, sender FROM messages WHERE direction = 'in' AND kind = 'task'")
    assert len(logged) == 1 and "Label" not in logged[0]["subject"]  # CV-1.7: logged without its text
    texting.poll(fake)
    assert len(phone["started"]) == 1  # read once


def test_CV_1_6_questions_go_out_numbered_and_a_numbered_reply_answers_them(phone):
    fake = phone["fake"]
    phone["outcomes"] += [{"status": "waiting_for_answer", "questions": ["Which one?", "By when?"]},
                          {"objective_met": True, "answer": "Done as asked."}]
    fake.receive(OWN, "Do the thing", from_me=True)
    texting.poll(fake)
    assert "1. Which one?\n2. By when?" in fake.sent[-1][1]
    fake.receive(OWN, "the first", from_me=True, at=time.time() + 1)
    texting.poll(fake)
    assert "couldn't match" in fake.sent[-1][1] and phone["answered"] == []
    fake.receive(OWN, "1. The first\n2. Friday", from_me=True, at=time.time() + 2)
    texting.poll(fake)
    assert phone["answered"][0][1] == ["The first", "Friday"]
    assert "Done as asked." in fake.sent[-1][1] and len(phone["started"]) == 1


def test_CV_1_2_the_same_text_shown_twice_starts_one_run(phone):
    fake = phone["fake"]
    phone["outcomes"].append({"objective_met": True, "answer": "ok"})
    at = time.time()
    fake.receive(OWN, "Label the new items", from_me=True, at=at)
    fake.receive(OWN, "Label the new items", from_me=False, at=at + 1)  # the owner's own conversation shows it twice
    texting.poll(fake)
    assert len(phone["started"]) == 1
