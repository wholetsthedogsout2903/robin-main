"""NF-7: the platform's model prompts live in bta/prompts/, one file each, and code only fills their placeholders."""

import re
from pathlib import Path
from string import Template

import pytest

from bta import prompts

DIR = Path(prompts.__file__).parent
FILES = sorted(p.stem for p in DIR.glob("*.md") if p.name != "README.md")


@pytest.mark.parametrize("name", FILES)
def test_NF_7_every_prompt_loads_with_its_placeholders_filled(name):
    text = (DIR / f"{name}.md").read_text()
    needed = {m.group("named") or m.group("braced") for m in Template.pattern.finditer(text)
              if m.group("named") or m.group("braced")}
    loaded = prompts.load(name, **{k: f"<{k}>" for k in needed})
    assert loaded.strip() and "$" not in loaded


def test_NF_7_the_readme_lists_every_prompt():
    listed = set(re.findall(r"^\| `(\w+)\.md` \|", (DIR / "README.md").read_text(), re.M))
    assert listed == set(FILES)


def test_NF_7_no_prompt_is_left_in_the_code():
    code = "\n".join(p.read_text() for p in Path("bta").rglob("*.py"))
    assert not re.search(r'^[A-Z_]*(SYSTEM|RULES|TASK)[A-Z_]* = f?"""', code, re.M)
