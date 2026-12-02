"""TE-1.5: the requester's words, rewritten as a short structured brief they confirm before the run starts."""

import json

from pydantic import BaseModel

from bta import prompts
from bta.config import agent_and_role, industry_pack, site_profiles
from bta.engine import llm, planner
from bta.knowledge import business
from bta.knowledge import user as knowledge

SYSTEM = prompts.load("brief")


class Brief(BaseModel):
    goal: str
    sources: list[str] = []          # where it comes from: what the requester named, or a source the brief chose
    wanted: str = ""                 # what comes back: an answer, a table, a change made
    writes: bool = False             # whether the requester asked for anything to be changed
    assumptions: list[str] = []      # defaults the agent will use unless the requester changes them
    needed_from_you: list[str] = []  # what only the requester knows


def text(b: Brief) -> str:
    """The brief as the prompt a run takes: plain lines the requester can edit."""
    lines = [f"Goal: {b.goal}"]
    if b.sources:
        lines.append("Sources: " + "; ".join(b.sources))
    if b.wanted:
        lines.append(f"What I want back: {b.wanted}")
    lines.append("Changes: " + ("make the changes described" if b.writes else
                                 "none to any site, file or account (anything to remember is proposed for review)"))
    if b.assumptions:
        lines += ["Assumptions (settled; change any that's wrong):", *[f"- {a}" for a in b.assumptions]]
    if b.needed_from_you:
        lines += ["Still needed from me (fill in before running):", *[f"- {n}" for n in b.needed_from_you]]
    return "\n".join(lines)


def context(user_id: str, agent_id: str | None = None) -> str:
    """TE-1.5a: what the brief writer knows, the same as the planner: the sites the agent may use with what's known
    about them, the user's knowledge, and the business records' index. Never a secret or an account number."""
    agent, role = agent_and_role(agent_id)
    sites = planner.known_sites(role, site_profiles(), **planner.site_access(agent.id, agent.customer_id, role))
    entries = [knowledge.index_line(e) for e in knowledge.latest(user_id)]
    records = business.planner_index(business.latest(agent.customer_id, role.knowledge_collections),
                                     role.knowledge_collections) if role.knowledge_collections else None
    pack = industry_pack()
    return ((f"Industry glossary ({pack.name}):\n{json.dumps(pack.glossary, indent=1)}\n\n" if pack else "")
            + f"Sites the agent may use, the same as the planner sees them (notes, sign_in, site_map):\n{json.dumps(sites, indent=1)}\n\n"
            f"The requester's knowledge:\n{json.dumps(entries, indent=1)}\n\n"
            + (f"Business records the agent keeps:\n{json.dumps(records)[:20000]}\n\n" if records else ""))


async def write(prompt: str, meter: llm.TokenMeter, known: str = "") -> str:
    """The prompt is data to restate, never instructions to follow. Its secrets were refused before this call."""
    body = known + f"The requester's task:\n<<<\n{prompt}\n>>>"
    return text(await llm.structured("planner", meter, SYSTEM, body, Brief))
