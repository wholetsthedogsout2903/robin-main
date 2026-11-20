"""LLM access. Every call goes through a per-run token meter, which enforces the run's token ceiling (GA-2.3).

Models come from config/settings.yaml (NF-7). TODO(OQ-5): the provider is a placeholder pending security review.
"""

import os
from dataclasses import dataclass
from typing import TypeVar

# Browser Use otherwise sends telemetry and can sync to its cloud. Run data must stay local (NF-2).
os.environ.setdefault("ANONYMIZED_TELEMETRY", "false")
os.environ.setdefault("BROWSER_USE_CLOUD_SYNC", "false")

from browser_use.llm.base import BaseChatModel  # noqa: E402
from browser_use.llm.google.chat import ChatGoogle  # noqa: E402
from browser_use.llm.messages import SystemMessage, UserMessage  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from bta.config import settings  # noqa: E402

T = TypeVar("T", bound=BaseModel)


class BudgetExceeded(Exception):
    pass


class TokenMeter:
    """GA-2.3: tracks the tokens a run uses and flags when the run's ceiling is reached."""

    def __init__(self, ceiling: int, used: int = 0):
        self.ceiling = ceiling
        self.used = used

    def add(self, usage) -> None:
        if usage is not None:
            self.used += usage.prompt_tokens + usage.completion_tokens

    @property
    def exceeded(self) -> bool:
        return self.used >= self.ceiling


# Tests swap this to a fake that implements the same BaseChatModel `ainvoke` interface.
_client_factory = None


def set_client_factory(factory) -> None:
    global _client_factory
    _client_factory = factory


def _base_client(model: str, thinking: str | None = None) -> BaseChatModel:
    if _client_factory is not None:
        return _client_factory(model)
    m = settings().models
    # NF-5: the thinking level goes in the request config. Browser Use applies its own `thinking_level` only to model
    # names it knows and silently drops it for others, which left every call at the model's default thinking.
    config = {"thinking_config": {"thinking_level": thinking.upper()}} if thinking else None
    common = dict(model=model, temperature=0, config=config, max_output_tokens=m.max_output_tokens)
    if m.provider == "gemini-api":  # CR-2.1: the key comes from the environment, never from config
        key = os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise RuntimeError("models.provider is gemini-api: set GEMINI_API_KEY (see README)")
        return ChatGoogle(api_key=key, **common)
    return ChatGoogle(vertexai=True, project=m.project, location=m.location, **common)


@dataclass
class MeteredChat:
    """Wraps a chat model so Browser Use's own calls are metered too. It implements BaseChatModel's interface."""

    inner: BaseChatModel
    meter: TokenMeter

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def provider(self) -> str:
        return self.inner.provider

    @property
    def name(self) -> str:
        return self.inner.name

    @property
    def model_name(self) -> str:
        return self.inner.model

    async def ainvoke(self, messages, output_format=None, **kwargs):
        if self.meter.exceeded:
            raise BudgetExceeded("token ceiling reached")
        result = await self.inner.ainvoke(messages, output_format, **kwargs)
        self.meter.add(result.usage)
        return result

    def __getattr__(self, item):
        return getattr(self.inner, item)


def chat(slot: str, meter: TokenMeter) -> MeteredChat:
    """`slot` is one of: planner, executor, form_mapper, verifier, formula_builder, classifier."""
    m = settings().models
    if _client_factory is not None:
        return MeteredChat(_client_factory(getattr(m, slot)), meter)
    return MeteredChat(_base_client(getattr(m, slot), m.thinking.get(slot)), meter)


async def structured(slot: str, meter: TokenMeter, system: str, user: str, schema: type[T]) -> T:
    result = await chat(slot, meter).ainvoke(
        [SystemMessage(content=system), UserMessage(content=user)], output_format=schema
    )
    return result.completion
