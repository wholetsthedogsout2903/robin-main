"""Text messages (doc 09 SM-1.6, SM-1.7): the text the agent would send, written but not sent.

There's no SMS provider yet (SM-1.1, OQ-8), so nothing leaves the platform: the run's report shows each text and who
it's for. Who it's for is decided from the role's text recipients (CH-3.1): the plan names what's needed (a kind of
work, a name, or the request's own words) and never a phone number. Code matches a name or a term first; failing that,
the classifier model picks one of the recipients' terms for the request, and nothing outside them. Anyone outside the
list is refused. The body is scanned for secrets before anything is written (CR-2.1).
"""

import json
import re

from bta import prompts
from bta.config import Agent, agents
from bta.engine import llm
from bta.knowledge import business
from bta.safety.sensitive import find_secrets

MAX_CHARS = 640                       # four SMS segments; longer belongs in an email
_LINK = re.compile(r"^https?://\S+$")


def _tool_error(message: str):
    from bta.tools.executor import ToolError
    return ToolError(message)


def _terms(value) -> list[str]:
    return [t for t in (business._norm(x) for x in re.split(r"[,;/]", str(value or ""))) if t]


def recipients(agent: Agent) -> list[dict]:
    """SM-1.7: the records this agent's role may text."""
    spec = agents()[agent.id][1].text_recipients
    if spec is None:
        return []
    records = business.latest(agent.customer_id, [spec.collection])
    return [r for r in records
            if all(business._norm(want) in _terms(r["fields"].get(field)) for field, want in spec.where.items())]


async def _term_for(wanted: str, terms: list[str], meter: llm.TokenMeter) -> str | None:
    """SM-1.7: the one recipient term the request needs, chosen by the classifier model from `terms` only."""
    from bta.tools.classify import UNSURE, _Batch
    body = json.dumps({"goal": "who to text: the kind of work this request needs",
                       "labels": {"recipient": terms}, "examples": [], "rows": [{"index": 0, "request": wanted}]},
                      ensure_ascii=False)
    result = await llm.structured("classifier", meter, prompts.load("classify"), body, _Batch)
    chosen = [v.value.strip() for r in result.rows if r.index == 0 for v in r.values]
    by_norm = {business._norm(t): t for t in terms}
    if len(chosen) == 1 and chosen[0].lower() != UNSURE and business._norm(chosen[0]) in by_norm:
        return by_norm[business._norm(chosen[0])]
    return None


async def pick(agent: Agent, wanted: str, meter: llm.TokenMeter) -> dict:
    """The one recipient for `wanted`: a recipient's name, a term of their `match` field, or the request's own words
    (a term in them, else the term the classifier model picks). None or several stop."""
    spec = agents()[agent.id][1].text_recipients
    pool = recipients(agent)
    if spec is None or not pool:
        raise _tool_error("this agent has no one it may text: the role lists no text recipients, or none are recorded")
    index = business.by_id(pool)
    want = business._norm(wanted)
    known = sorted({t for r in pool for t in _terms(r["fields"].get(spec.match))})
    found = [r for r in pool if business._norm(business.name(r, index)) == want] or \
            [r for r in pool if want in _terms(r["fields"].get(spec.match))] or \
            [r for r in pool if any(re.search(rf"\b{re.escape(t)}\b", want) for t in _terms(r["fields"].get(spec.match)))]
    if not found and known and want and not re.fullmatch(r"[\d\s()+.-]+", want):  # a number is never a request
        term = await _term_for(wanted, known, meter)
        found = [r for r in pool if term in _terms(r["fields"].get(spec.match))] if term else []
    if not found:
        raise _tool_error(f"no one to text for '{wanted[:200]}'; recipients cover: {', '.join(known) or 'nothing yet'}")
    if len(found) > 1:
        raise _tool_error(f"several people could get the text for '{wanted[:200]}' "
                          f"({', '.join(business.name(r, index) for r in found)}); say which one")
    if not str(found[0]["fields"].get(spec.phone) or "").strip():
        raise _tool_error(f"{business.name(found[0], index)} has no {spec.phone} recorded")
    return found[0]


async def run(agent: Agent, operation: str, args: dict, run_id: str | None, meter: llm.TokenMeter) -> dict:
    if operation != "draft_text":  # SM-1.6: there's no send operation until a provider is connected
        raise _tool_error(f"'{operation}' is not an operation of Text messages")
    body = re.sub(r"[ \t]+([:,.;])", r"\1", re.sub(r"[ \t]{2,}", " ", str(args.get("body") or ""))).strip()  # an empty value filled in
    body = re.sub(r"(?<!\.)\.\.(?!\.)", ".", body)  # a value's own full stop, then the template's
    links = [x for x in re.split(r"[\s,]+", str(args.get("links") or "")) if x]
    bad = [x for x in links if not _LINK.match(x)]
    if bad:
        raise _tool_error(f"'links' needs web addresses: {', '.join(bad)}")
    message = "\n".join([body, *links])
    if not body:
        raise _tool_error("the text has no body")
    if len(message) > MAX_CHARS:
        raise _tool_error(f"the text is {len(message)} characters; keep it under {MAX_CHARS}")
    if find_secrets(message):  # CR-2.1
        raise _tool_error("the text looks like it contains a secret; nothing was written")
    spec = agents()[agent.id][1].text_recipients
    r = await pick(agent, str(args.get("to") or ""), meter)
    return {"to": business.name(r, {r["id"]: r}), "phone": business.mask(r["fields"][spec.phone]),
            "message": message, "sent": False,
            "next": "Not sent: texting isn't connected yet. This is the text the agent would send."}
