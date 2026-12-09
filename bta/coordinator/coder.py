"""A subagent that works on files in code: an open-source coding agent, run as a separate program in a workspace of
its own that holds copies of its files. It writes and runs its own analysis, and ends by writing its report to a file
in the workspace. It only ever reads: no write permission is ever carried out through it."""

import asyncio
import json
import os
import shutil
from pathlib import Path

from bta import config, prompts
from bta.coordinator import store
from bta.coordinator.brief import Brief
from bta.coordinator.catalog import Catalog
from bta.engine.run_context import StopRun
from bta.safety.sensitive import find_secrets, scrub
from bta.tools import files

REPORT = "report.json"
NOTES = "notes.md"
NOTES_CHARS = 1500
# Commands the coding agent's shell may never run: reaching the network, installing, or touching version control.
DENIED_COMMANDS = ["curl *", "wget *", "ssh *", "scp *", "nc *", "pip *", "pip3 *", "uv *", "npm *", "npx *",
                   "brew *", "git *", "open *", "sudo *"]
# What it may do: read and write in its own folder, and run its shell. Everything else is refused.
PERMISSIONS = ([{"action": "*", "resource": "*", "effect": "deny"}]
               + [{"action": a, "resource": "*", "effect": "allow"} for a in ("read", "glob", "grep", "edit", "shell")]
               + [{"action": "shell", "resource": c, "effect": "deny"} for c in DENIED_COMMANDS]
               + [{"action": a, "resource": "*", "effect": "deny"}
                  for a in ("webfetch", "websearch", "subagent", "external_directory")]
               + [{"action": "edit", "resource": r, "effect": "deny"} for r in ("*opencode.json*", "*.opencode*")])
# Its own settings, which it may never write: they'd change what it's allowed to do.
OWN_SETTINGS = ("opencode.json", "opencode.jsonc", ".opencode")
SANDBOX_EXEC = "/usr/bin/sandbox-exec"


class CoderMissing(Exception):
    pass


def _path(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else config.ROOT / path


def _model(slot: str = "executor") -> tuple[str, dict, dict]:
    """The coding agent's model (the subagent's slot in settings: the learner's for a learner, else the executor's),
    its provider settings, and the environment its provider reads. Only what the model's provider needs is passed on;
    no other secret is ever in its environment."""
    m = config.settings().models
    model = getattr(m, slot) or m.executor
    if m.provider == "vertex-gemini":
        env = {"GOOGLE_CLOUD_PROJECT": m.project, "GOOGLE_VERTEX_LOCATION": m.location}
        adc = Path(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
                   or Path.home() / ".config" / "gcloud" / "application_default_credentials.json")
        if adc.exists():
            env["GOOGLE_APPLICATION_CREDENTIALS"] = str(adc)
        return (f"google-vertex/{model}",
                {"google-vertex": {"settings": {"project": m.project, "location": m.location}}}, env)
    return f"google/{model}", {}, {"GOOGLE_GENERATIVE_AI_API_KEY": os.environ.get("GEMINI_API_KEY", "")}


def workspace(run_id: str, ref: str) -> Path:
    return config.settings().data_path / "work" / run_id / ref


def own_dir(ws: Path) -> Path:
    """The coding agent's own folder, beside its workspace: its settings, shell, home and logs."""
    return ws.parent / f"{ws.name}.agent"


def _sb(path: Path) -> str:
    return json.dumps(str(path))


def sandbox(ws: Path, own: Path, python: Path) -> Path:
    """The shell every command of the coding agent runs in: an operating-system sandbox with no network, that can't
    read the home folder, the platform's code or its data (credentials, other runs, the file store) and writes only
    in the workspace, never the agent's own settings. Its Python is readable. Returns the shell's path, kept outside
    the workspace so the agent can't change it. Without a sandbox on this machine the agent doesn't run."""
    if not Path(SANDBOX_EXEC).exists():
        raise CoderMissing("there's no sandbox for the coding agent's shell on this machine (sandbox-exec), so it "
                           "isn't run")
    readable = {ws, python.parent.parent, Path(os.path.realpath(python)).parent.parent}
    profile = "\n".join([
        "(version 1)", "(allow default)", "(deny network*)",
        f"(deny file-read* (subpath {_sb(Path.home())}) (subpath {_sb(config.ROOT)}) "
        f"(subpath {_sb(config.settings().data_path)}))",
        "(allow file-read* " + " ".join(f"(subpath {_sb(p)})" for p in sorted(readable)) + ")",
        "(deny file-write*)",
        f"(allow file-write* (subpath {_sb(ws)}) (subpath \"/private/tmp\") (subpath \"/private/var/folders\") "
        "(subpath \"/dev\"))",
        "(deny file-write* " + " ".join(f"(subpath {_sb(ws / n)})" for n in OWN_SETTINGS) + ")"])
    (own / "shell.sb").write_text(profile + "\n")
    shell = own / "shell"
    shell.write_text(f'#!/bin/sh\nexec {SANDBOX_EXEC} -f "{own / "shell.sb"}" /bin/sh "$@"\n')
    shell.chmod(0o555)
    return shell


def prepare(ws: Path, customer_id: str, names: list[str], cat: Catalog,
            slot: str = "executor") -> tuple[list[str], dict]:
    """The workspace: read-only copies of the brief's files; beside it, the coding agent's own folder with its
    settings, its sandboxed shell and a private home, so it reads no one's own settings. Returns the copies' names
    and the environment it runs with."""
    c = cat.coding_agent
    if not c or not _path(c.command).exists() or not _path(c.python).exists():
        raise CoderMissing("the coding agent isn't set up: config/coordinator.yaml's coding_agent names a program "
                           "or Python that isn't there")
    own = own_dir(ws)
    for d in (ws, own):
        if d.exists():
            shutil.rmtree(d)
    ws.mkdir(parents=True)
    for d in ("config/opencode", "data", "state", "cache"):
        (own / d).mkdir(parents=True, exist_ok=True)
    shell = sandbox(ws, own, _path(c.python))
    copies = []
    for name in names:
        f = files.resolve(customer_id, name)
        dest = ws / Path(f["name"]).name
        files.copy_out(f, str(dest))
        dest.chmod(0o444)
        copies.append(dest.name)
    model, providers, provider_env = _model(slot)
    (own / "config" / "opencode" / "opencode.json").write_text(json.dumps({
        "$schema": "https://opencode.ai/config.json", "model": model, "providers": providers, "shell": str(shell),
        "autoupdate": False, "share": "disabled", "permissions": PERMISSIONS}, indent=2))
    python_dir = str(_path(c.python).parent)
    env = {"PATH": f"{python_dir}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(own), "LANG": "en_US.UTF-8",
           "XDG_CONFIG_HOME": str(own / "config"), "XDG_DATA_HOME": str(own / "data"),
           "XDG_STATE_HOME": str(own / "state"), "XDG_CACHE_HOME": str(own / "cache"), **provider_env}
    return copies, env


def _event_text(e: dict) -> str:
    """One line for the run's log from a coding agent event: the command or file it used."""
    part = e.get("part") or {}
    if e.get("type") == "tool_use":
        inp = (part.get("state") or {}).get("input") or {}
        what = inp.get("command") or inp.get("filePath") or inp.get("path") or inp.get("pattern") or json.dumps(inp)
        return f"{part.get('tool', 'tool')}: {scrub(str(what))[:300]}"
    if e.get("type") == "text":
        return scrub(str(part.get("text", "")))[:300]
    return ""


def _tokens(e: dict) -> int:
    """The tokens one step of the coding agent used, toward the run's ceiling. It sends its whole conversation every
    step, mostly read back from the model's cache; a cached token counts a tenth, as it's priced."""
    t = ((e.get("part") or {}).get("tokens") or {}) if e.get("type") == "step_finish" else {}
    return int(t.get("input") or 0) + int(t.get("output") or 0) + int(t.get("reasoning") or 0) + \
        int((t.get("cache") or {}).get("read") or 0) // 10


def read_report(ws: Path) -> dict | None:
    try:
        rep = json.loads((ws / REPORT).read_text())
    except (OSError, ValueError):
        return None
    return rep if isinstance(rep, dict) else None


def _notes(ws: Path) -> str:
    try:
        return scrub((ws / NOTES).read_text())[-NOTES_CHARS:]
    except OSError:
        return ""


def _clean(items, keys: tuple[str, ...], limit: int) -> list[dict]:
    """Findings from the report file, each one kept to its fields, scrubbed, and left out if it holds a secret."""
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        row = {k: scrub(str(it.get(k, "")))[:limit] for k in keys}
        if row[keys[0]].strip() and not find_secrets(" ".join(row.values())):
            out.append(row)
    return out


async def code_task(co, sub: dict, b: Brief, cat: Catalog, report) -> dict:
    """Runs one subagent in the coding agent and returns its report, built with `report` (the workers' report
    maker). Stopped by time, it reports its own running notes, unchecked."""
    ctx = co.ctx
    ws = workspace(ctx.run_id, b.ref)
    tokens0 = ctx.meter.used
    try:
        copies, env = prepare(ws, ctx.agent.customer_id, b.files, cat,
                              slot="learner" if b.type == "learner" else "executor")
    except (CoderMissing, files.FileError) as e:
        return report(b, "blocked", [], final=str(e))
    from bta.coordinator.workers import _given  # the facts and, for a learning type, the industry's terms
    task = prompts.load(
        "subagent_coder", type_rules=prompts.load(f"subagent_{b.type.replace('-', '_')}"),
        files=", ".join(copies), python="./.venv/bin/python", notes_file=NOTES, report_file=REPORT,
        goal=b.goal, done_when=b.done_when, given_facts=_given(b, cat),
        session_knowledge=store.facts_text(ctx.run_id, limit=4000))
    store.set_brief_text(sub["id"], task)
    (ws / ".venv").symlink_to(_path(cat.coding_agent.python).parent.parent)  # so ./.venv/bin/python works there
    errors = (own_dir(ws) / "stderr.log").open("wb")
    proc = await asyncio.create_subprocess_exec(
        str(_path(cat.coding_agent.command)), "run", "--standalone", "--format", "json", "--title", b.ref, task,
        cwd=str(ws), env=env, stdout=asyncio.subprocess.PIPE, stderr=errors)
    step, stopped = 0, ""
    log = (own_dir(ws) / "events.jsonl").open("w")

    def on_line(line: bytes) -> None:
        nonlocal step
        log.write(line.decode("utf-8", "replace") + "\n")
        try:
            e = json.loads(line)
        except ValueError:
            return
        if not isinstance(e, dict):
            return
        ctx.meter.used += _tokens(e)
        text = _event_text(e)
        if e.get("type") == "tool_use":
            step += 1
            store.add_call(ctx.run_id, sub["id"], step, "", {"action": text}, "")
        if text:
            ctx.emit(sub["seq"], "action" if e.get("type") == "tool_use" else "note", text)
        ctx.check_controls()  # the stop button, the kill switch and the token ceiling stop it too

    async def read_events():
        # Read in chunks, not lines: one event can be as long as a command's whole output.
        pending = b""
        while chunk := await proc.stdout.read(1 << 16):
            pending += chunk
            *lines, pending = pending.split(b"\n")
            for line in lines:
                if line.strip():
                    on_line(line)
        if pending.strip():
            on_line(pending)

    try:
        await asyncio.wait_for(read_events(), timeout=cat.coding_agent.max_seconds)
        await proc.wait()
    except asyncio.TimeoutError:
        stopped = f"stopped by time after {cat.coding_agent.max_seconds} seconds"
    except StopRun:
        proc.kill()
        raise
    except Exception as e:  # its output couldn't be read: what it wrote in its folder still stands
        stopped = f"its output couldn't be read: {scrub(str(e))[:200]}"
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        log.close()
        errors.close()
        for name in copies:  # the copies of the customer's files aren't kept; scripts, notes and report are
            (ws / name).unlink(missing_ok=True)
    rep = read_report(ws)
    tokens = ctx.meter.used - tokens0
    if rep is None:
        err = (own_dir(ws) / "stderr.log").read_text(errors="replace")
        final = stopped or f"it ended without writing its report{': ' + scrub(err)[-300:] if err.strip() else ''}"
        return report(b, "not_done", [], final=final, notes=_notes(ws), tokens=tokens)
    findings = _clean(rep.get("findings"), ("fact", "evidence"), 1000)
    for f in findings:
        store.add_fact(ctx.run_id, f["fact"], by=b.ref, evidence=f["evidence"], from_report=sub["id"])
    status = "done" if rep.get("done") and findings else ("partial" if findings else "not_done")
    extra = {"missing": m} if (m := _clean(rep.get("missing"), ("what", "why"), 200)[:10]) else {}
    return report(b, status, findings, left=scrub(str(rep.get("left") or ""))[:1000], tokens=tokens, **extra)
