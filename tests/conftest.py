"""Test fixtures. Tests never call a real LLM; they use FakeLLM. Browser tests use a private sandbox on port
8011 and a temporary config and data directory. Only fake credentials are used (CR-2.1 to CR-2.3)."""

import shutil
import threading
import time
from pathlib import Path

import pytest
import yaml
from browser_use.llm.views import ChatInvokeCompletion, ChatInvokeUsage

ROOT = Path(__file__).resolve().parent.parent
SANDBOX_PORT = 8011


class FakeLLM:
    """Implements BaseChatModel.ainvoke. `responses` maps an output schema's class name to a value, a list of
    values (consumed in order; the last one repeats), or a callable taking the messages."""

    model = provider = name = "fake"

    def __init__(self):
        from bta.engine.planner import Triage
        from bta.engine.self_answer import SelfAnswers
        from bta.coordinator.checker import CheckVerdict
        self.responses: dict = {"Triage": Triage(),  # TE-2.3d: by default nothing asked is findable
                                "SelfAnswers": SelfAnswers(),  # TE-2.3e: nor answered by its sources
                                "CheckVerdict": CheckVerdict(checked="checked")}  # CO-1.7: by default no gap
        self.calls: list[tuple[str, str]] = []

    async def ainvoke(self, messages, output_format=None, **kwargs):
        key = output_format.__name__ if output_format else "text"
        text = "\n".join(str(m.content) for m in messages)
        self.calls.append((key, text))
        r = self.responses[key]
        if isinstance(r, list):
            value = r.pop(0) if len(r) > 1 else r[0]
        else:
            value = r(text) if callable(r) else r
        usage = ChatInvokeUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110, prompt_cached_tokens=None,
                                prompt_cache_creation_tokens=None, prompt_image_tokens=None)
        return ChatInvokeCompletion(completion=value, usage=usage)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    shutil.copytree(ROOT / "config", cfg)
    for f in (cfg / "sites").glob("*.yaml"):
        f.write_text(f.read_text().replace(":8001", f":{SANDBOX_PORT}"))
    # Doc 11: tests use the neutral pack, and the roles read its collections.
    (cfg / "industries" / "neutral").mkdir(parents=True)
    shutil.copy(ROOT / "tests" / "fixtures" / "neutral_pack.yaml", cfg / "industries" / "neutral" / "pack.yaml")
    (cfg / "settings.yaml").write_text((cfg / "settings.yaml").read_text() + "\nindustry: neutral\n")
    raw = yaml.safe_load((cfg / "agent.yaml").read_text())
    for r in raw["roles"]:
        r["knowledge_collections"] = ["place", "item", "account", "party", "agreement", "rule", "label_rule", "note", "system"]
        if r.get("text_recipients"):  # SM-1.7: the neutral pack's parties with kind "helper", matched by skill
            r["text_recipients"] = {"collection": "party", "where": {"kinds": "helper"}, "match": "skills"}
    (cfg / "agent.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))
    co = yaml.safe_load((cfg / "coordinator.yaml").read_text())  # the coordinator reads the neutral pack's too
    co["coordinator"]["reads"]["records"] = raw["roles"][0]["knowledge_collections"]
    co["coordinator"]["text_recipients"] = {"collection": "party", "where": {"kinds": "helper"}, "match": "skills"}
    (cfg / "coordinator.yaml").write_text(yaml.safe_dump(co, sort_keys=False))
    monkeypatch.setenv("BTA_DATA_DIR", str(tmp_path / "data"))
    import bta.config as c
    monkeypatch.setattr(c, "CONFIG_DIR", cfg)
    for fn in (c.settings, c.agents, c.site_profiles, c.service_profiles, c.industry_pack, c.config_users):
        fn.cache_clear()
    from bta import db
    from bta.engine import llm
    db.init()
    yield cfg
    llm.set_client_factory(None)
    for fn in (c.settings, c.agents, c.site_profiles, c.service_profiles, c.industry_pack, c.config_users):
        fn.cache_clear()


@pytest.fixture
def fake_llm():
    from bta.engine import llm
    f = FakeLLM()
    llm.set_client_factory(lambda model: f)
    return f


@pytest.fixture(scope="session")
def sandbox_server():
    import uvicorn

    from sandbox.app import app
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=SANDBOX_PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    yield
    server.should_exit = True


@pytest.fixture
def sandbox(sandbox_server):
    from sandbox import app as sb
    sb.reset()
    return sb


@pytest.fixture
def seeded_credentials():
    from bta.accounts import credentials
    from bta.config import agent_and_role
    from sandbox.app import FAKE_CREDENTIALS
    agent, _ = agent_and_role()
    for site, c in FAKE_CREDENTIALS.items():
        credentials.save(agent.id, site, c["username"], c["password"], c["totp_secret"], "store", "test")
    return agent


@pytest.fixture
def make_ctx():
    """A RunContext for a run row in the test database."""
    from bta import db
    from bta.config import agent_and_role, site_profiles
    from bta.engine.llm import TokenMeter
    from bta.engine.run_context import RunContext

    def make(user_id: str = "alice", prompt: str = "test", **kw) -> RunContext:
        agent, role = agent_and_role()
        run_id = db.create_run(agent.id, user_id, prompt)
        return RunContext(run_id=run_id, user_id=user_id, agent=agent, role=role, profiles=site_profiles(),
                          meter=TokenMeter(role.limits.max_tokens_per_run), **kw)
    return make
