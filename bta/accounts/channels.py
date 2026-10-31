"""Channel service (doc 09): the agent's identity and the channels it receives on.

Only email is built (CH-1.2). SMS, Slack and Teams are P1 (interface): they can be named in site profiles, and a
challenge that can only be answered through one of them stops the run with "channel not supported" (VF-2.5).
Receiving is the `read` action; sending (`send`, CH-3.1) isn't built.
"""

import asyncio
import time

from bta import db
from bta.accounts import connected
from bta.accounts import credentials
from bta.accounts import mailbox
from bta.config import BUILT_CHANNELS, Agent, SiteProfile, VerificationChannel, settings
from bta.engine.run_context import RunContext

CLOCK_SKEW_SECONDS = 5


def account(agent_id: str, channel_type: str) -> dict | None:
    return db.one("SELECT * FROM channel_accounts WHERE agent_id = ? AND type = ?", agent_id, channel_type)


def accounts(agent_id: str) -> list[dict]:
    return db.query("SELECT * FROM channel_accounts WHERE agent_id = ? ORDER BY type", agent_id)


def save_account(agent: Agent, channel_type: str, backend: str, address: str, secret: dict, entered_by: str) -> None:
    """CH-1.3/1.4: the secret goes to the secrets store; only a reference row is kept."""
    credentials.save_channel_secret(agent.id, channel_type, {"backend": backend, "address": address, **secret},
                                    entered_by)
    db.execute(
        "INSERT INTO channel_accounts (customer_id, agent_id, type, backend, address, secret_path, status, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 'ok', ?) ON CONFLICT(agent_id, type) DO UPDATE SET backend = excluded.backend, "
        "address = excluded.address, secret_path = excluded.secret_path, status = 'ok', updated_at = excluded.updated_at",
        agent.customer_id, agent.id, channel_type, backend, address,
        credentials.channel_path(agent.id, channel_type), db.now())


def set_status(agent_id: str, channel_type: str, status: str) -> None:
    db.update("channel_accounts", {"agent_id": agent_id, "type": channel_type}, status=status, updated_at=db.now())


def usable(agent_id: str, ch: VerificationChannel) -> bool:
    """VF-2.1: a channel can answer a challenge if it's built, configured on the site, and connected (or sandbox)."""
    if ch.type not in BUILT_CHANNELS or not ch.sender:
        return False
    return ch.sandbox_inbox or account(agent_id, ch.type) is not None


def _agent(agent_id: str) -> Agent:
    from bta.config import agent_and_role
    agent, _ = agent_and_role()
    assert agent.id == agent_id  # one agent in this build
    return agent


def check(agent_id: str, channel_type: str) -> str:
    """CH-1.5: confirms access without reading any message content. Returns the connected address."""
    secret = credentials.channel_secret(agent_id, channel_type, None)
    if not secret:
        raise mailbox.MailboxError(f"no {channel_type} channel connected")
    if secret["backend"] == "imap":
        return mailbox.imap_check(secret)
    if secret["backend"] == "gmail":
        return connected.check_google(_agent(agent_id))
    raise mailbox.MailboxError(f"unknown backend {secret['backend']}")


def _messages(ctx: RunContext, site: SiteProfile, ch: VerificationChannel, since: float) -> list[mailbox.Message]:
    if ch.sandbox_inbox:
        return mailbox.sandbox_messages(site.login_config.login_url, ch.sender, since)
    secret = credentials.channel_secret(ctx.agent.id, ch.type, ctx.run_id)  # CH-2.3: every read is audited
    if not secret:
        raise mailbox.MailboxError(f"no {ch.type} channel connected")
    if secret["backend"] == "imap":
        return mailbox.imap_messages(secret, ch.sender, since)
    return mailbox.gmail_messages(connected.google_session(ctx.agent, ctx.run_id), ch.sender, since)


async def wait_for_code(ctx: RunContext, site: SiteProfile, ch: VerificationChannel, since: float,
                        used: set[str]) -> str | None:
    """CH-2.1/VF-2.2: poll for a new message from the expected sender and return only the code. None on timeout.

    `used` holds message ids already tried in this run, so a late or repeated message is never typed twice.
    """
    cfg = settings().verification
    since -= CLOCK_SKEW_SECONDS
    deadline = time.monotonic() + cfg.wait_seconds
    while time.monotonic() < deadline:
        ctx.check_controls()
        for m in sorted(await asyncio.to_thread(_messages, ctx, site, ch, since), key=lambda m: -m.received):
            if m.id in used:
                continue
            code = mailbox.extract_code(m.text, ch.code_pattern)
            if code:
                used.add(m.id)
                return code
        await asyncio.sleep(cfg.poll_seconds)
    return None
