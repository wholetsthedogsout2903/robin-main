"""The platform's model prompts, one file each (README.md lists them). They hold no customer, site or industry
detail: that comes from config and is added to the user message at run time."""

from pathlib import Path
from string import Template

_DIR = Path(__file__).parent


def load(prompt: str, /, **values: str) -> str:
    """A prompt's text, with $placeholders filled in from values."""
    text = (_DIR / f"{prompt}.md").read_text().removesuffix("\n")
    return Template(text).substitute(values) if values else text
