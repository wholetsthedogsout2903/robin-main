"""The Messages app on this Mac as a texts backend (doc 09 SM-1.4): texts in and out through the Apple ID signed in
to Messages, iMessage or a text relayed by its iPhone. Deterministic code, no LLM.

Reading: Messages' own database, opened read-only, and only the rows from the numbers asked for (CH-2.1): nothing
from anyone else is read. In the Mac owner's own conversation with themselves, their messages show as sent by them;
those count too, except the agent's own replies, which start with its name. Sending: the Messages app, by
AppleScript, with the number and text passed as arguments, never pasted into the script.

Needs, once: Full Disk Access for the program that runs this (to read the database), and permission to control
Messages (asked the first time it sends). A fake backend for tests and evals is in tests.
"""

import re
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path

DB = Path.home() / "Library" / "Messages" / "chat.db"
APPLE_EPOCH = 978307200          # Messages counts time from 2001-01-01
NANO = 1_000_000_000
SEND_TIMEOUT = 30

_SEND = """on run argv
  set theNumber to item 1 of argv
  set theText to item 2 of argv
  tell application "Messages"
    try
      send theText to participant theNumber of (1st account whose service type = iMessage)
    on error
      send theText to participant theNumber of (1st account whose service type = SMS)
    end try
  end tell
end run"""


class MessagesError(Exception):
    pass


@dataclass
class Text:
    id: str            # Messages' own id for the message
    sender: str        # the number (or Apple ID address) it came from, normalized
    received: float    # unix time
    text: str
    service: str       # iMessage or SMS
    from_me: bool      # sent from this Apple ID: only read in the owner's conversation with themselves


def normalize(number: str) -> str:
    """A phone number as +<digits> (ten digits are taken as US), or an address lowercased. '' if it's neither."""
    s = str(number or "").strip()
    if "@" in s:
        return s.lower()
    digits = re.sub(r"\D", "", s)
    if len(digits) == 10:
        digits = "1" + digits
    return f"+{digits}" if 10 < len(digits) <= 15 else ""


def _body(blob: bytes | None) -> str:
    """The text of a message Messages kept only as a rich-text archive (newer macOS leaves `text` empty)."""
    if not blob or b"NSString" not in blob:
        return ""
    rest = blob.split(b"NSString", 1)[1][5:]
    if not rest:
        return ""
    if rest[0] == 0x81:
        n, start = int.from_bytes(rest[1:3], "little"), 3
    elif rest[0] == 0x82:
        n, start = int.from_bytes(rest[1:4], "little"), 4
    else:
        n, start = rest[0], 1
    return rest[start:start + n].decode("utf-8", errors="replace")


def _connect(path: Path) -> sqlite3.Connection:
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        c.execute("SELECT 1 FROM message LIMIT 1")
        return c
    except sqlite3.Error as e:
        raise MessagesError(f"can't read Messages' database ({e}): give the program running this Full Disk Access in "
                            "System Settings > Privacy & Security, then start it again") from e


def check(path: Path = DB) -> str:
    """CH-1.5: confirms Messages' database can be read, without reading any message."""
    _connect(path).close()
    return "Messages on this Mac"


def fetch(numbers: set[str], since: float, own: set[str] = frozenset(), path: Path = DB) -> list[Text]:
    """Texts received after `since` from `numbers`, oldest first. A message this Apple ID sent counts only in a
    conversation with one of `own` (the owner texting themselves)."""
    want = sorted({normalize(n) for n in numbers} - {""})
    if not want:
        return []
    mine = sorted({normalize(n) for n in own} - {""})
    c = _connect(path)
    try:
        rows = c.execute(
            f"SELECT m.guid, m.text, m.attributedBody, m.date, m.is_from_me, m.service, h.id FROM message m "
            f"JOIN handle h ON h.ROWID = m.handle_id WHERE m.date > ? AND h.id IN ({','.join('?' * len(want))}) "
            f"AND (m.is_from_me = 0 OR h.id IN ({','.join('?' * len(mine)) or 'NULL'})) ORDER BY m.date",
            (int((since - APPLE_EPOCH) * NANO), *want, *mine)).fetchall()
    finally:
        c.close()
    out = []
    for guid, text, blob, date, from_me, service, handle in rows:
        body = (text or _body(blob)).replace("￼", "").strip()   # an attachment's placeholder isn't text
        if body:
            out.append(Text(guid, normalize(handle), date / NANO + APPLE_EPOCH, body, service or "", bool(from_me)))
    return out


def send(number: str, text: str) -> None:
    to = normalize(number)
    if not to:
        raise MessagesError("not a phone number")
    try:
        p = subprocess.run(["osascript", "-e", _SEND, to, text], capture_output=True, text=True, timeout=SEND_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        raise MessagesError("Messages didn't answer in time") from e
    if p.returncode != 0:
        raise MessagesError(f"Messages didn't send it: {p.stderr.strip()[:200]}")
