"""Web UI (doc 06): the six MVP screens, server-rendered with plain styling.

New task, Credentials, Live run, Run history, Knowledge, Admin. Runs execute in this same process (one service,
one process), as background tasks on the server's event loop.
"""

import asyncio
import base64
import csv
import hashlib
import hmac
import html
import io
import json
import secrets
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from bta import db, prompts
from bta.knowledge import business, onboarding
from bta.accounts import sites as sites_store
from bta.accounts import credentials, people
from bta.tools import files
from bta.knowledge import lessons
from bta.knowledge import user as knowledge
from bta.engine import brief, llm
from bta.safety.sensitive import scrub
from bta.engine import metrics
from bta.engine import orchestrator
from bta.tools import pdf
from bta.engine import questions, review
from bta.web.auth import can_view_run, check_password
from bta.config import BUILT_CHANNELS, agent_and_role, agents, config_file_text, settings, site_profiles, users
from bta.knowledge.user import FormulaError, FormulaSpec, KnowledgeRejected


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    db.purge_expired(settings().retention_days)  # NF-2
    orchestrator.recover_interrupted()  # NF-3
    questions.expire()  # TE-2.3a
    review.expire()  # TE-2.13
    ticker = asyncio.create_task(_scheduler())
    yield
    ticker.cancel()


app = FastAPI(title="Browser Task Agent", lifespan=lifespan)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
_tasks: set[asyncio.Task] = set()
COOKIE = "bta_session"


# --- sessions and access (NF-1) ---------------------------------------------------------------------------

def _key() -> bytes:
    path = settings().data_path / "session.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secrets.token_bytes(32))
        path.chmod(0o600)
    return path.read_bytes()


def _sign(user_id: str) -> str:
    sig = hmac.new(_key(), user_id.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{user_id}:{sig}".encode()).decode()


def current_user(request: Request):
    try:
        user_id, sig = base64.urlsafe_b64decode(request.cookies.get(COOKIE, "")).decode().rsplit(":", 1)
    except Exception:
        return None
    if not hmac.compare_digest(sig, hmac.new(_key(), user_id.encode(), hashlib.sha256).hexdigest()):
        return None
    return users().get(user_id)


def require(request: Request, *roles: str):
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    if roles and user.role not in roles:
        raise HTTPException(status_code=403, detail="You don't have access to this page.")
    return user


def require_field_placer(request: Request):
    """PDF-1.7: the field editor is for an agent's manager or an admin."""
    user = require(request)
    if not business.can_decide(user.id, agent_and_role()[0].customer_id):
        raise HTTPException(status_code=403, detail="You don't have access to this page.")
    return user


def render(request: Request, name: str, user, status_code: int = 200, **ctx) -> HTMLResponse:
    unread = db.one("SELECT COUNT(*) n FROM notifications WHERE user_id = ? AND read = 0", user.id)["n"] if user else 0
    return templates.TemplateResponse(request, name, {"user": user, "unread": unread, **ctx}, status_code=status_code)


def _run_or_404(run_id: str, user) -> dict:
    run = db.get_run(run_id)
    if not run or not can_view_run(user, run, agent_and_role(run["agent_id"])[0].manager_id):
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = "", message: str = ""):
    return render(request, "login.html", None, error=error, message=message, google=people.google_client() is not None,
                  signup=people.sign_up_open())


@app.post("/login")
def login(request: Request, user_id: str = Form(...), password: str = Form(...)):
    user = check_password(user_id, password)
    if user is None:
        return RedirectResponse("/login?error=1", status_code=303)
    resp = RedirectResponse("/", status_code=303)
    # Lax, not Strict: a Strict cookie isn't sent when Google's consent screen redirects back (CA-1.1), so the user
    # would look signed out. Lax still keeps it off cross-site POSTs.
    resp.set_cookie(COOKIE, _sign(user.id), httponly=True, samesite="lax")
    return resp


# --- invitations and Google sign-in (NF-1a, NF-1b) ---------------------------------------------------------------

OAUTH_COOKIE = "bta_google_state"


def _signed(value: str) -> str:
    return value + "." + hmac.new(_key(), value.encode(), hashlib.sha256).hexdigest()


def _unsigned(value: str) -> str | None:
    body, _, sig = (value or "").rpartition(".")
    ok = body and hmac.compare_digest(sig, hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest())
    return body if ok else None


def _signed_in(user) -> RedirectResponse:
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(COOKIE, _sign(user.id), httponly=True, samesite="lax")
    return resp


def _google_callback_url(request: Request) -> str:
    origin = people.google_origin()
    return origin + "/auth/google/callback" if origin else str(request.url_for("google_callback"))


@app.get("/auth/google")
def google_start(request: Request, invite: str = ""):
    if people.google_client() is None:
        raise HTTPException(status_code=404)
    origin = people.google_origin()
    here = f"{request.url.scheme}://{request.url.netloc}"
    if origin and here != origin:  # start on the registered address, so the state cookie is there when Google returns
        return RedirectResponse(origin + "/auth/google" + (f"?invite={quote(invite)}" if invite else ""),
                                status_code=303)
    state = secrets.token_urlsafe(24)
    resp = RedirectResponse(people.google_auth_url(state, _google_callback_url(request)), status_code=303)
    resp.set_cookie(OAUTH_COOKIE, _signed(f"{state}|{invite}"), httponly=True, samesite="lax", max_age=600)
    return resp


@app.get("/auth/google/callback", name="google_callback")
def google_callback(request: Request, code: str = "", state: str = ""):
    saved = _unsigned(request.cookies.get(OAUTH_COOKIE, ""))
    expected, _, invite = (saved or "").partition("|")
    if not saved or not code or not hmac.compare_digest(expected, state):
        return RedirectResponse("/login?message=" + quote("Google sign-in didn't complete; try again"), status_code=303)
    try:
        claims = people.google_identity(code, _google_callback_url(request))
        user = people.sign_in_with_google(claims, invite or None)
    except (people.PeopleError, ValueError) as e:
        back = f"/invite/{invite}" if invite else "/login"
        return RedirectResponse(f"{back}?message={quote(str(e))}", status_code=303)
    resp = _signed_in(user)
    resp.delete_cookie(OAUTH_COOKIE)
    return resp


@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request, message: str = ""):
    """NF-1d: open only on an install with no admin yet."""
    return render(request, "signup.html", None, open=people.sign_up_open(), message=message,
                  min_password=people.MIN_PASSWORD, status_code=200 if people.sign_up_open() else 410)


@app.post("/signup")
def signup(name: str = Form(...), email: str = Form(...), password: str = Form(...), confirm: str = Form(...)):
    if password != confirm:
        return RedirectResponse(f"/signup?message={quote('The passwords differ')}", status_code=303)
    try:
        user = people.sign_up(agent_and_role()[0].customer_id, name, email, password)
    except people.PeopleError as e:
        return RedirectResponse(f"/signup?message={quote(str(e))}", status_code=303)
    return _signed_in(user)


@app.get("/invite/{token}", response_class=HTMLResponse)
def invite_page(request: Request, token: str, message: str = ""):
    try:
        person = people.open_invite(token)
    except people.PeopleError as e:
        return render(request, "invite.html", None, person=None, message=str(e), status_code=410)
    return render(request, "invite.html", None, person=person, token=token, message=message,
                  google=people.google_client() is not None, min_password=people.MIN_PASSWORD)


@app.post("/invite/{token}")
def invite_accept(token: str, password: str = Form(...), confirm: str = Form(...)):
    if password != confirm:
        return RedirectResponse(f"/invite/{token}?message={quote('The passwords differ')}", status_code=303)
    try:
        user = people.accept_with_password(token, password)
    except people.PeopleError as e:
        return RedirectResponse(f"/invite/{token}?message={quote(str(e))}", status_code=303)
    return _signed_in(user)


@app.post("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE)
    return resp


# --- 1. New task ------------------------------------------------------------------------------------------

def _start(run_id: str) -> None:
    from bta.coordinator import loop
    run = db.get_run(run_id)
    coordinator = ((run or {}).get("flags") or {}).get("engine") == "coordinator"
    task = asyncio.create_task(loop.execute(run_id) if coordinator else orchestrator.execute(run_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


SCHEDULE_CHECK_SECONDS = 30


async def _scheduler() -> None:
    """Starts the scheduled tasks that are due, every half minute, as coordinator runs in this process."""
    from bta.coordinator import loop, schedules
    while True:
        try:
            for run_id in schedules.start_due():
                task = asyncio.create_task(loop.execute(run_id))
                _tasks.add(task)
                task.add_done_callback(_tasks.discard)
        except Exception as e:  # a bad schedule mustn't stop the others for good
            print(f"scheduler: {scrub(str(e))[:300]}")
        await asyncio.sleep(SCHEDULE_CHECK_SECONDS)


def _agent_choices() -> list:
    """The agents a task from this page can go to: the planner flow's. The coordinator runs from `bta co run`."""
    from bta.coordinator import catalog
    co = catalog.load().agent_id
    return [a for a, _ in agents().values() if a.id != co]


@app.get("/", response_class=HTMLResponse)
def new_task(request: Request, error: str = ""):
    user = require(request)
    return render(request, "new_task.html", user, error=error, sites=site_profiles(), agents=_agent_choices())


@app.post("/tasks/brief", response_class=HTMLResponse)
async def task_brief(request: Request, prompt: str = Form(...), agent_id: str = Form("")):
    """TE-1.5: the task restated as a brief, shown for the requester to edit before Run."""
    user = require(request)
    try:
        orchestrator.screen(prompt, agent_id or None)  # the same refusals as a run, before any model sees the prompt
        written = await brief.write(prompt, llm.TokenMeter(settings().budgets.get("brief_tokens", 20000)),
                                    brief.context(user.id, agent_id or None))
    except orchestrator.PromptRejected as e:
        return render(request, "new_task.html", user, error=str(e), sites=site_profiles(), agents=_agent_choices())
    except Exception as e:
        return render(request, "new_task.html", user, error="The brief couldn't be written (" + scrub(str(e))[:200]
                      + "). Run the task as written or try again.", sites=site_profiles(), agents=_agent_choices())
    return render(request, "task_brief.html", user, brief=written, original=prompt, agent_id=agent_id,
                  agents=_agent_choices())


@app.post("/runs")
async def submit_run(request: Request, prompt: str = Form(...), agent_id: str = Form(""), original: str = Form("")):
    user = require(request)
    try:
        keep = bool(original.strip()) and original != prompt  # TE-1.5: a confirmed brief keeps the requester's words
        if keep:
            orchestrator.screen(original, agent_id or None)
        run_id = orchestrator.submit(prompt, user.id, agent_id or None)  # GA-1.6: the user picks the agent
        if keep:
            db.update("runs", {"id": run_id}, flags={"original_prompt": original})
    except orchestrator.PromptRejected as e:
        # CR-2.7: the rejected prompt is not stored or echoed back.
        return render(request, "new_task.html", user, error=str(e), sites=site_profiles(), agents=_agent_choices())
    _start(run_id)
    return RedirectResponse(f"/runs/{run_id}/live", status_code=303)


# --- 3. Live run ------------------------------------------------------------------------------------------

@app.get("/runs/{run_id}/live", response_class=HTMLResponse)
def live(request: Request, run_id: str):
    user = require(request)
    run = _run_or_404(run_id, user)
    events = db.events(run_id)
    shots = [e for e in events if e["screenshot_ref"]]
    feed = [e for e in events if e["type"] not in ("screenshot", "error_trace")]
    return render(request, "live.html", user, run=run, subtasks=db.subtasks(run_id), feed=feed[-60:],
                  latest_shot=shots[-1]["screenshot_ref"] if shots else None)


@app.post("/runs/{run_id}/stop")
def stop(request: Request, run_id: str):
    user = require(request)
    try:
        orchestrator.request_stop(run_id, user.id)  # GA-3.8
    except orchestrator.PromptRejected as e:
        raise HTTPException(status_code=403, detail=str(e))
    return RedirectResponse(f"/runs/{run_id}/live", status_code=303)


# --- Scheduled tasks -------------------------------------------------------------------------------------

def _schedule_or_404(sid: str, user):
    from bta.coordinator import schedules
    s = schedules.get(sid)
    if s is None or (user.role != "admin" and s["user_id"] != user.id):
        raise HTTPException(status_code=404, detail="Schedule not found")
    return s


def _schedules_page(request: Request, user, error: str = "", form: dict | None = None, status_code: int = 200):
    from bta.coordinator import schedules
    return render(request, "schedules.html", user, status_code=status_code, error=error, form=form or {},
                  schedules=schedules.listed(None if user.role == "admin" else user.id),
                  weekdays=schedules.WEEKDAYS)


@app.get("/schedules", response_class=HTMLResponse)
def schedules_page(request: Request):
    return _schedules_page(request, require(request))


@app.post("/schedules", response_class=HTMLResponse)
def schedule_create(request: Request, prompt: str = Form(...), cadence: str = Form(...), at_time: str = Form(...),
                    weekday: int = Form(0), monthday: int = Form(1), timezone: str = Form("UTC"),
                    hold_writes: str = Form("")):
    from bta.coordinator import schedules
    user = require(request)
    try:
        schedules.create(user.id, prompt, cadence, at_time, timezone, weekday, monthday, bool(hold_writes))
    except (schedules.ScheduleError, orchestrator.PromptRejected) as e:
        # CR-2.7: a refused task isn't stored or echoed back
        keep = isinstance(e, schedules.ScheduleError)
        return _schedules_page(request, user, error=str(e), status_code=400,
                               form={"prompt": prompt if keep else "", "cadence": cadence, "at_time": at_time,
                                     "weekday": weekday, "monthday": monthday, "hold_writes": bool(hold_writes)})
    return RedirectResponse("/schedules", status_code=303)


@app.post("/schedules/{sid}/{how}")
def schedule_change(request: Request, sid: str, how: str):
    from bta.coordinator import schedules
    user = require(request)
    _schedule_or_404(sid, user)
    if how == "pause":
        schedules.set_active(sid, False)
    elif how == "resume":
        schedules.set_active(sid, True)
    elif how == "delete":
        schedules.delete(sid)
    else:
        raise HTTPException(status_code=404)
    return RedirectResponse("/schedules", status_code=303)


# --- 4. Run history ---------------------------------------------------------------------------------------

@app.get("/runs", response_class=HTMLResponse)
def history(request: Request):
    user = require(request)
    agent, _ = agent_and_role()
    if user.role == "admin" or user.id == agent.manager_id:
        runs = db.query("SELECT * FROM runs ORDER BY created_at DESC LIMIT 200")
    else:
        runs = db.query("SELECT * FROM runs WHERE user_id = ? ORDER BY created_at DESC LIMIT 200", user.id)
    return render(request, "runs.html", user, runs=runs)


@app.get("/runs/{run_id}", response_class=HTMLResponse)
def run_detail(request: Request, run_id: str, error: str = ""):
    user = require(request)
    run = _run_or_404(run_id, user)
    events = [e for e in db.events(run_id) if e["type"] != "error_trace" or user.role == "admin"]
    agent, _ = agent_and_role(run["agent_id"])
    can_answer = user.id in (run["user_id"], agent.manager_id)  # TE-2.3b
    steps_by_subtask: dict = {}
    for st in db.agent_steps(run_id):  # UO-1.2b
        steps_by_subtask.setdefault(st["subtask_index"], []).append(st)
    return render(request, "run_detail.html", user, run=run, subtasks=db.subtasks(run_id), events=events,
                  steps_by_subtask=steps_by_subtask,
                  agent=agent, pending=questions.pending(run_id) if can_answer else None, error=error,
                  out_files=db.query("SELECT * FROM files WHERE run_id = ? ORDER BY created_at", run_id))


@app.post("/runs/{run_id}/answer")
async def answer(request: Request, run_id: str):
    """TE-2.3a / TE-2.3b: answers from the requester or the agent's manager; the run then plans again."""
    user = require(request)
    _run_or_404(run_id, user)
    form = await request.form()
    q = questions.pending(run_id)
    answers = [str(form.get(f"answer_{i}", "")) for i in range(len(q["items"]) if q else 0)]
    try:
        orchestrator.request_answer(run_id, user.id, answers)
    except orchestrator.PromptRejected as e:
        return RedirectResponse(f"/runs/{run_id}?error={html.escape(str(e))}", status_code=303)
    _start(run_id)
    return RedirectResponse(f"/runs/{run_id}/live", status_code=303)


@app.post("/runs/{run_id}/subtasks/{n}/{how}")
async def recover(request: Request, run_id: str, n: int, how: str):
    """TE-5.7 / TE-5.8: retry or re-plan one subtask of a stopped run."""
    user = require(request)
    _run_or_404(run_id, user)
    try:
        if how == "retry":
            orchestrator.request_retry(run_id, user.id, n)
        elif how == "replan":
            await orchestrator.request_replan(run_id, user.id, n)
        else:
            raise HTTPException(status_code=404)
    except orchestrator.PromptRejected as e:
        return RedirectResponse(f"/runs/{run_id}?error={html.escape(str(e))}", status_code=303)
    _start(run_id)
    return RedirectResponse(f"/runs/{run_id}/live", status_code=303)


@app.get("/files/{file_id}")
def download_file(request: Request, file_id: str):
    """FS-1.2: a run's output files are downloadable from its detail page."""
    user = require(request)
    f = files.get(file_id)
    if f is None:
        raise HTTPException(status_code=404)
    if f["run_id"]:
        _run_or_404(f["run_id"], user)
    return FileResponse(f["path"], media_type={".csv": "text/csv", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}.get(Path(f["name"]).suffix.lower(), "application/pdf"),
                        filename=f["name"])


@app.get("/files", response_class=HTMLResponse)
def file_list(request: Request):
    """FS-1.2 / PDF-1.7: the customer's stored files, each with the field editor."""
    user = require(request)
    agent, _ = agent_and_role()
    return render(request, "files.html", user, files=list(reversed(files.listing(agent.customer_id))),
                  can_place=business.can_decide(user.id, agent.customer_id))


def _stored_pdf(file_id: str) -> dict:
    f = files.get(file_id)
    if f is None or f["customer_id"] != agent_and_role()[0].customer_id:
        raise HTTPException(status_code=404)
    return f


@app.get("/files/{file_id}/fields", response_class=HTMLResponse)
def field_editor(request: Request, file_id: str):
    """PDF-1.7: place fields on a flat PDF by drawing boxes on its pages, like an e-signature tool."""
    user = require_field_placer(request)
    f = _stored_pdf(file_id)
    existing = pdf.list_fields(pdf.PdfReader(io.BytesIO(files.read(f))))
    stem = f["name"][:-4] if f["name"].lower().endswith(".pdf") else f["name"]
    is_template = (f["origin"] or {}).get("kind") == "fields placed"  # a template is edited in place by default
    return render(request, "field_editor.html", user, f=f, existing=existing,
                  suggested=f["name"] if is_template else f"{stem} (template).pdf")


@app.post("/files/{file_id}/fields")
async def save_fields(request: Request, file_id: str):
    """PDF-1.7: the placed fields are written to a new file; the source is never changed (PDF-1.1)."""
    user = require_field_placer(request)
    f = _stored_pdf(file_id)
    body = await request.json()
    name = str(body.get("name") or "").strip()
    try:
        if not name.lower().endswith(".pdf"):
            raise files.FileError("the new file's name must end in .pdf")
        if not body.get("fields"):
            raise files.FileError("draw at least one field first")
        data = pdf.replace_fields(pdf.PdfReader(io.BytesIO(files.read(f))), body["fields"])
        out = files.add_edited(f["customer_id"], name, data, f, user.id)
    except (pdf.PdfError, files.FileError) as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return JSONResponse({"id": out["id"], "name": out["name"]})


@app.post("/runs/{run_id}/resume")
async def resume(request: Request, run_id: str):
    user = require(request)
    try:
        orchestrator.request_resume(run_id, user.id)  # TE-5.4
    except orchestrator.PromptRejected as e:
        raise HTTPException(status_code=400, detail=str(e))
    _start(run_id)
    return RedirectResponse(f"/runs/{run_id}/live", status_code=303)


@app.get("/runs/{run_id}/output.{fmt}")
def download(request: Request, run_id: str, fmt: str):
    """UO-1.6: extracted outputs as CSV or JSON."""
    user = require(request)
    _run_or_404(run_id, user)
    rows = [{"subtask": s["idx"] + 1, **r} for s in db.subtasks(run_id) for r in (s["output"] or [])]
    if fmt == "json":
        return JSONResponse(rows, headers={"Content-Disposition": f"attachment; filename=run-{run_id}.json"})
    if fmt == "csv":
        buf = io.StringIO()
        fields = list(dict.fromkeys(k for r in rows for k in r))
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=run-{run_id}.csv"})
    raise HTTPException(status_code=404)


@app.get("/runs/{run_id}/coordinator", response_class=HTMLResponse)
def coordinator_log(request: Request, run_id: str):
    """Everything a coordinated run kept: each turn as shown and decided, each subagent's brief, steps and report."""
    from bta.coordinator import logview
    user = require(request)
    _run_or_404(run_id, user)
    return HTMLResponse(logview.page(run_id, shot_url=lambda ref: f"/screenshots/{ref}"))


@app.get("/screenshots/{run_id}/{name}")
def screenshot(request: Request, run_id: str, name: str):
    user = require(request)
    _run_or_404(run_id, user)
    path = settings().data_path / "screenshots" / run_id / Path(name).name
    if not path.exists():
        raise HTTPException(status_code=404)
    return FileResponse(path)


# --- notifications (UO-1.4) ---------------------------------------------------------------------------------

@app.get("/notifications", response_class=HTMLResponse)
def notifications(request: Request):
    user = require(request)
    items = db.query("SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 100", user.id)
    db.execute("UPDATE notifications SET read = 1 WHERE user_id = ?", user.id)
    return render(request, "notifications.html", user, items=items)


# --- 2. Credentials ---------------------------------------------------------------------------------------

def config_site_names() -> dict[str, str]:
    from bta.config import _file_site_profiles
    return {i: p.name for i, p in _file_site_profiles().items()}


SITE_FIELDS = ("name", "base_url", "login_url", "allowed_domains", "logged_in_selector", "mfa_type", "notes")


def _sites_page(request: Request, user, message: str = "", form: dict | None = None, editing: str = "",
                status_code: int = 200) -> HTMLResponse:
    return render(request, "sites.html", user, sites=site_profiles(), message=message, form=form or {},
                  editing=editing, editing_builtin=bool(editing) and sites_store.is_builtin(editing),
                  removed=[(i, config_site_names().get(i, i)) for i in sites_store.removed_builtins()],
                  default_selector=sites_store.SIGNED_IN_DEFAULT, status_code=status_code)


def _site_form(name: str, base_url: str, login_url: str, allowed_domains: str, logged_in_selector: str,
               mfa_type: str, notes: str) -> dict:
    return {"name": name, "base_url": base_url, "login_url": login_url, "domains": allowed_domains,
            "selector": logged_in_selector, "mfa_type": mfa_type, "notes": notes}


@app.get("/admin/sites", response_class=HTMLResponse)
def sites_page(request: Request, message: str = "", copy: str = ""):
    """`copy` starts the add form with another site's settings: the same site again, for another login."""
    user = require(request, "admin")
    form = sites_store.form_values(copy) if copy else None
    return _sites_page(request, user, message, form=form)


@app.get("/admin/sites/{site_id}/edit", response_class=HTMLResponse)
def site_edit_page(request: Request, site_id: str):
    user = require(request, "admin")
    form = sites_store.form_values(site_id)
    if form is None:
        raise HTTPException(status_code=404, detail="Site not found")
    return _sites_page(request, user, form=form, editing=site_id)


@app.post("/admin/sites", response_class=HTMLResponse)
def site_add(request: Request, name: str = Form(""), base_url: str = Form(""), login_url: str = Form(""),
             allowed_domains: str = Form(""), logged_in_selector: str = Form(""), mfa_type: str = Form("none"),
             notes: str = Form("")):
    user = require(request, "admin")
    try:
        row = sites_store.create(user, name=name, base_url=base_url, login_url=login_url, domains=allowed_domains,
                                 selector=logged_in_selector, mfa_type=mfa_type, notes=notes)
    except sites_store.SiteError as e:
        return _sites_page(request, user, f"Not added: {e}", _site_form(name, base_url, login_url, allowed_domains,
                                                                        logged_in_selector, mfa_type, notes), status_code=400)
    return RedirectResponse(f"/admin/sites?message={quote('Added ' + row['name'] + '. Add its login under Credentials.')}",
                            status_code=303)


@app.post("/admin/sites/{site_id}", response_class=HTMLResponse)
def site_update(request: Request, site_id: str, name: str = Form(""), base_url: str = Form(""),
                login_url: str = Form(""), allowed_domains: str = Form(""), logged_in_selector: str = Form(""),
                mfa_type: str = Form("none"), notes: str = Form("")):
    user = require(request, "admin")
    try:
        row = sites_store.update(user, site_id, name=name, base_url=base_url, login_url=login_url,
                                 domains=allowed_domains, selector=logged_in_selector, mfa_type=mfa_type, notes=notes)
    except sites_store.SiteError as e:
        return _sites_page(request, user, f"Not saved: {e}", _site_form(name, base_url, login_url, allowed_domains,
                                                                        logged_in_selector, mfa_type, notes),
                           editing=site_id, status_code=400)
    return RedirectResponse(f"/admin/sites?message={quote('Saved ' + row['name'] + ' (version ' + str(row['version']) + ').')}",
                            status_code=303)


@app.post("/admin/sites/{site_id}/restore", response_class=HTMLResponse)
def site_restore(request: Request, site_id: str):
    user = require(request, "admin")
    try:
        sites_store.restore(user, site_id)
    except sites_store.SiteError as e:
        return _sites_page(request, user, f"Not restored: {e}", status_code=400)
    return RedirectResponse(f"/admin/sites?message={quote('Restored ' + site_id + '. Enter its login again under Credentials.')}",
                            status_code=303)


@app.post("/admin/sites/{site_id}/delete", response_class=HTMLResponse)
def site_delete(request: Request, site_id: str):
    user = require(request, "admin")
    try:
        sites_store.delete(user, site_id)
    except sites_store.SiteError as e:
        return _sites_page(request, user, f"Not removed: {e}", status_code=400)
    return RedirectResponse(f"/admin/sites?message={quote('Removed ' + site_id + ' and its stored logins.')}", status_code=303)


@app.get("/credentials", response_class=HTMLResponse)
def credentials_page(request: Request, message: str = ""):
    user = require(request)
    agent, _ = agent_and_role()
    rows = []
    for site in site_profiles().values():
        if site.login_config is None:  # SP-1.1: a public site has nothing to sign in with
            continue
        for label in credentials.accounts(agent.id, site.id) or [""]:  # CR-1.1a: one row per login
            key = credentials.key(site.id, label)
            ref = credentials.ref(agent.id, key)
            if ref is None:
                status = "missing"
            elif ref["status"] == "login_failing":
                status = "login failing"
            else:
                status = "from secrets store" if ref["source"] == "store" else "entered manually"
            rows.append({"site": site, "label": label, "key": key, "status": status, "ref": ref,
                         "can_delete": bool(ref and _may_change_login(user, ref))})
    from bta.accounts import channels
    from bta.config import CHANNEL_TYPES
    connected = {a["type"]: a for a in channels.accounts(agent.id)}
    channel_rows = [{"type": t, "account": connected.get(t), "supported": t in BUILT_CHANNELS} for t in CHANNEL_TYPES]
    from bta.accounts import connected as connected_accounts
    google = connected_accounts.account(agent.customer_id, "google")
    docusign = connected_accounts.account(agent.customer_id, "docusign")
    return render(request, "credentials.html", user, rows=rows, message=message, channel_rows=channel_rows,
                  google=google, docusign=docusign)


@app.get("/connect/google")
def connect_google(request: Request):
    """CA-1.1: send the customer to Google's consent screen. They never see a client id, a file, or a token."""
    from bta.accounts import connected
    user = require(request)
    try:
        return RedirectResponse(connected.start_google_consent(user.id), status_code=303)
    except connected.NotConnected as e:
        return RedirectResponse(f"/credentials?message={e}", status_code=303)


def connect_google_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    """Google sends the customer back here. The pending consent is found by its state, not by the session cookie, and
    the result is shown on this page, so it's visible even if the browser didn't send the session cookie."""
    from bta.accounts import channels
    from bta.accounts import connected
    agent, _ = agent_and_role()

    def done(title: str, detail: str, status: int = 200) -> HTMLResponse:
        return HTMLResponse(f"<!doctype html><title>{html.escape(title)}</title><body style='font-family:sans-serif;"
                            f"margin:2em'><h1>{html.escape(title)}</h1><p>{html.escape(detail)}</p>"
                            "<p><a href='/credentials'>Back to Credentials and channels</a></p>", status_code=status)
    if error:
        return done("Google sign-in was cancelled", f"Google said: {error}", 400)
    try:
        acct = connected.finish_google_consent(agent, state, code)
    except Exception as e:  # never shows tokens; the message is Google's or ours
        print(f"[connect google] failed: {type(e).__name__}: {e}", flush=True)
        return done("Google sign-in failed", f"{type(e).__name__}: {str(e)[:300]}", 400)
    channels.save_account(agent, "email", "gmail", acct["account"], {}, "web")  # CH-2.4: Gmail through it
    return done("Google account connected", f"{acct['account']} is connected with read-only access to Gmail and "
                                            "Google Sheets.")


# The callback path follows settings.yaml google_oauth.redirect_uri, which must match a redirect URI registered on
# autotab-lite's OAuth client in Google Cloud.
def _google_callback_path() -> str:
    from urllib.parse import urlsplit
    return urlsplit(settings().google_oauth.get("redirect_uri", "")).path or "/connect/google/callback"


app.add_api_route(_google_callback_path(), connect_google_callback, methods=["GET"])


@app.get("/connect/docusign")
def connect_docusign(request: Request):
    """CA-1.9: send the customer to DocuSign's sign-in and consent page."""
    from bta.accounts import connected
    user = require(request)
    try:
        return RedirectResponse(connected.start_docusign_consent(user.id), status_code=303)
    except connected.NotConnected as e:
        return RedirectResponse(f"/credentials?message={e}", status_code=303)


@app.get("/connect/docusign/callback")
def connect_docusign_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    """DocuSign sends the customer back here; the pending consent is found by its state (as Google's)."""
    from bta.accounts import connected
    agent, _ = agent_and_role()

    def done(title: str, detail: str, status: int = 200) -> HTMLResponse:
        return HTMLResponse(f"<!doctype html><title>{html.escape(title)}</title><body style='font-family:sans-serif;"
                            f"margin:2em'><h1>{html.escape(title)}</h1><p>{html.escape(detail)}</p>"
                            "<p><a href='/credentials'>Back to Credentials and channels</a></p>", status_code=status)
    if error:
        return done("DocuSign sign-in was cancelled", f"DocuSign said: {error}", 400)
    try:
        acct = connected.finish_docusign_consent(agent, state, code)
    except Exception as e:  # never shows tokens
        print(f"[connect docusign] failed: {type(e).__name__}: {e}", flush=True)
        return done("DocuSign sign-in failed", f"{type(e).__name__}: {str(e)[:300]}", 400)
    return done("DocuSign connected", f"{acct['account']} is connected. The agent can prepare draft envelopes; "
                                      "sending them stays with you.")


def _may_change_login(user, ref: dict) -> bool:
    """CR-1.5: people replace or delete logins they entered; an admin may change any, including ones stored from the CLI."""
    return user.role == "admin" or (ref["source"] == "manual" and ref["entered_by"] == user.id)


@app.post("/credentials/{site_id}")
def save_credentials(request: Request, site_id: str, username: str = Form(...), password: str = Form(...),
                     totp_secret: str = Form("")):
    """CR-1.3 / CR-1.4: a masked form, separate from runs. Values go straight to the secrets store."""
    user = require(request)
    agent, _ = agent_and_role()
    site = site_profiles().get(site_id.partition("@")[0])  # CR-1.1a: "<site>@<login label>"
    if site is None or not site.manual_entry_allowed:  # CR-1.2
        raise HTTPException(status_code=403, detail="Manual entry isn't allowed for this site.")
    existing = credentials.ref(agent.id, site_id)
    if existing and not _may_change_login(user, existing):
        raise HTTPException(status_code=403, detail="These credentials are managed by someone else.")
    try:
        credentials.save(agent.id, site_id, username, password, totp_secret.replace(" ", "") or None, "manual", user.id)
    except Exception:
        return RedirectResponse("/credentials?message=The+TOTP+secret+isn't+valid.", status_code=303)
    return RedirectResponse("/credentials?message=Saved.", status_code=303)


@app.post("/credentials/{site_id}/delete")
def delete_credentials(request: Request, site_id: str):
    """CR-1.5: users can replace or delete credentials they entered."""
    user = require(request)
    agent, _ = agent_and_role()
    ref = credentials.ref(agent.id, site_id)
    if not ref or not _may_change_login(user, ref):
        raise HTTPException(status_code=403, detail="You can only delete credentials you entered.")
    credentials.delete(agent.id, site_id, user.id)
    return RedirectResponse("/credentials?message=Deleted.", status_code=303)


# --- 5. Knowledge -----------------------------------------------------------------------------------------

TYPES = ["formula", "procedure", "default", "definition"]


def _with_readable(entries: list[dict]) -> list[dict]:
    for e in entries:
        if e["type"] == "formula" and e["formula_spec"]:
            e["readable"] = knowledge.readable(FormulaSpec(**e["formula_spec"]))
    return entries


@app.get("/knowledge", response_class=HTMLResponse)
def knowledge_page(request: Request, user_id: str = ""):
    user = require(request)
    if user_id and user_id != user.id:
        require(request, "admin")  # UK-3.5: admins can view any user's knowledge, read-only
        entries, owner = knowledge.latest(user_id), user_id
    else:
        entries, owner = knowledge.latest(user.id), user.id
    grouped = {t: [e for e in _with_readable(entries) if e["type"] == t] for t in TYPES}
    return render(request, "knowledge.html", user, grouped=grouped, owner=owner, read_only=owner != user.id,
                  all_users=users().values() if user.role == "admin" else [])


def _edit_form(request: Request, user, entry: dict | None = None, type_: str = "procedure", **ctx) -> HTMLResponse:
    return render(request, "knowledge_edit.html", user, entry=entry or {}, type_=type_, types=TYPES,
                  sites=site_profiles(), **ctx)


# --- 5. Knowledge: Business tab (doc 11) ----------------------------------------------------------------------

@app.get("/knowledge/business", response_class=HTMLResponse)
def business_page(request: Request, message: str = ""):
    user = require(request)
    agent, _ = agent_and_role()
    records = business.latest(agent.customer_id)
    index = business.by_id(business.latest(agent.customer_id, include_retired=True))
    shown = [{"id": r["id"], "collection": r["collection"], "name": business.name(r, index), "version": r["version"],
              "fields": business.shown_fields(r, index), "external_ids": r["external_ids"] or {}} for r in records]
    sets = business.change_sets(agent.customer_id)
    for cs in sets:  # BK-1.5: account numbers stay masked on screen
        for it in cs["items"]:
            fields = business.collection(it["collection"]).fields
            for side in ("before", "after"):
                if it.get(side):
                    it[side] = {k: business.mask(v) if fields.get(k) and fields[k].type == "account_number" else v
                                for k, v in it[side].items()}
    return render(request, "business.html", user, records=shown, change_sets=sets, message=message,
                  proposals=business.proposals(agent.customer_id), lessons=lessons.active(agent.customer_id)[:100],
                  can_decide=business.can_decide(user.id, agent.customer_id))


@app.post("/knowledge/business/file")
async def add_from_file(request: Request, file: UploadFile = File(...), what: str = Form(...)):
    """FS-1.1 / BK-5: the manager uploads a list they have; the knowledge agent reads it and drafts the change set,
    in the manager's own words ("Add my contractors")."""
    user = require(request)
    agent, _ = agent_and_role()
    if not business.can_decide(user.id, agent.customer_id):
        raise HTTPException(status_code=403)
    keeper = next((a for a, r in agents().values() if "business_knowledge" in r.allowed_services), None)
    if keeper is None:
        return RedirectResponse("/knowledge/business?message=No+agent+keeps+the+business+records", status_code=303)
    try:
        f = files.add_bytes(agent.customer_id, file.filename or "", await file.read(), user.id)
        run_id = orchestrator.submit(f"{what.strip()} (the file {f['name']})", user.id, keeper.id)
    except (files.FileError, orchestrator.PromptRejected) as e:
        return RedirectResponse(f"/knowledge/business?message={html.escape(str(e))}", status_code=303)
    _start(run_id)
    return RedirectResponse(f"/runs/{run_id}/live", status_code=303)


@app.get("/knowledge/onboarding", response_class=HTMLResponse)
def onboarding_page(request: Request, message: str = ""):
    """BK-6.3 / BK-6.4: what the checklist still lacks, per group record, as questions answered in one place."""
    user = require(request)
    agent, _ = agent_and_role()
    ob = onboarding.checklist()
    groups = onboarding.completeness(agent.customer_id)
    links = {(i.collection, ch.collection): ch.link for i in (ob.checklist if ob else []) for ch in i.children}
    for g in groups:
        for x in g["gaps"]:
            x.__dict__["inputs"] = [(f, business.collection(x.child).fields[f]) for f in
                                    onboarding.child_fields(x.child, links[(x.collection, x.child)])] if x.child else []
    return render(request, "onboarding.html", user, groups=groups, imports=ob.imports if ob else [], message=message,
                  can_decide=business.can_decide(user.id, agent.customer_id))


@app.post("/knowledge/onboarding/answers")
async def onboarding_answers(request: Request):
    """BK-6.3: the answers become one change set (BK-5). The manager's own answers are applied (BK-5.3); anyone
    else's wait for the manager's review."""
    user = require(request)
    agent, _ = agent_and_role()
    form = await request.form()
    answers = {k: str(v) for k, v in form.items() if k.startswith(("field:", "child:")) and str(v).strip()}
    if not answers:
        return RedirectResponse("/knowledge/onboarding?message=Nothing+was+answered", status_code=303)
    changes = onboarding.answers_to_changes(answers, business.latest(agent.customer_id))
    try:
        cs_id, issues = business.draft(agent.customer_id, changes, user.id, None, {"source": "onboarding answers"})
    except business.BusinessError as e:
        return RedirectResponse(f"/knowledge/onboarding?message={html.escape(str(e))}", status_code=303)
    if issues:
        text = "Not saved: " + "; ".join(i.message for i in issues[:5])
        return RedirectResponse(f"/knowledge/onboarding?message={html.escape(text)}", status_code=303)
    if business.can_decide(user.id, agent.customer_id):
        business.apply(cs_id, user.id)
        return RedirectResponse(f"/knowledge/onboarding?message=Saved+as+change+set+{cs_id}", status_code=303)
    db.notify(agent.manager_id, None, "change_set", f"Change set {cs_id} (onboarding answers) waits for your review.")
    return RedirectResponse(f"/knowledge/onboarding?message=Saved+as+change+set+{cs_id}%2C+which+waits+for+the+manager",
                            status_code=303)


@app.post("/knowledge/onboarding/import/{n}")
async def onboarding_import(request: Request, n: int):
    """BK-6.2: one of the pack's imports, briefed for the requester to check before Run (TE-1.5a); its rows come back
    as one change set to review."""
    user = require_field_placer(request)
    ob = onboarding.checklist()
    if ob is None or not 0 <= n < len(ob.imports):
        raise HTTPException(status_code=404)
    imp = ob.imports[n]
    try:  # TE-1.5a: an import is briefed like any task, so the requester sees and can change where it will look
        written = await brief.write(imp.prompt.strip(), llm.TokenMeter(settings().budgets.get("brief_tokens", 20000)),
                                    brief.context(user.id))
    except Exception as e:
        msg = html.escape("The brief couldn't be written: " + scrub(str(e))[:200])
        return RedirectResponse(f"/knowledge/onboarding?message={msg}", status_code=303)
    fields = onboarding.import_fields(imp)
    return render(request, "task_brief.html", user, brief=written + (f"\n\n{fields}" if fields else ""),
                  original=onboarding.import_prompt(imp), agent_id="", agents=_agent_choices())


def _review_rows(cs: dict) -> list[dict]:
    """BK-5.3a: each item with its fields as the review form shows them: editable values as text, the rest as shown."""
    index = business.by_id(business.latest(cs["customer_id"], include_retired=True))
    index.update({it["record_id"]: {"id": it["record_id"], "collection": it["collection"], "fields": it["after"]}
                  for it in cs["items"] if it["op"] == "add"})  # links to records added in this set
    rows = []
    for i, it in enumerate(cs["items"]):
        c = business.collection(it["collection"])
        fields = []
        for k, fd in c.fields.items():
            v, was = (it["after"] or {}).get(k), (it["before"] or {}).get(k)
            if it["after"] is None or (v is None and fd.type not in business.EDITABLE):
                continue
            shown = business.shown_fields({"collection": it["collection"], "fields": {k: v}}, index).get(k, "") \
                if v is not None else ""
            fields.append({"name": k, "type": fd.type, "options": fd.options, "value": v if fd.type == "facts" else
                           ("" if v is None else str(v)), "shown": shown, "changed": was != v,
                           "editable": fd.type in business.EDITABLE})
        rows.append({"i": i, "item": it, "fields": fields})
    return rows


@app.get("/knowledge/changes/{cs_id}", response_class=HTMLResponse)
def review_change_set(request: Request, cs_id: str, message: str = ""):
    """BK-5.3a: the manager goes through a change set item by item before applying it."""
    user = require(request)
    cs = business.change_set(cs_id)
    if cs is None or cs["customer_id"] != agent_and_role()[0].customer_id:
        raise HTTPException(status_code=404)
    return render(request, "change_set.html", user, cs=cs, rows=_review_rows(cs), message=message,
                  can_decide=business.can_decide(user.id, cs["customer_id"]) and cs["status"] == "waiting_for_review")


def _review_form(cs: dict, form) -> tuple[set[int], dict[int, dict], dict[int, str]]:
    """BK-5.3a: the items left ticked, each value the reviewer changed, and their feedback per item."""
    keep = {int(k.split(":")[1]) for k in form if k.startswith("keep:")}
    feedback = {int(k.split(":")[1]): str(v).strip() for k, v in form.items() if k.startswith("fb:") and str(v).strip()}
    edits: dict[int, dict] = {}
    for row in _review_rows(cs):
        for f in row["fields"]:
            if not f["editable"]:
                continue
            if f["type"] == "facts":
                prefix = f"fact:{row['i']}:{f['name']}:"
                new = {k[len(prefix):]: str(v).strip() for k, v in form.items() if k.startswith(prefix)}
                if new != {k: str(v) for k, v in (f["value"] or {}).items()}:
                    edits.setdefault(row["i"], {})[f["name"]] = new
            else:
                new = str(form.get(f"f:{row['i']}:{f['name']}", f["value"])).strip()
                if new != f["value"].strip():
                    edits.setdefault(row["i"], {})[f["name"]] = new
    return keep, edits, feedback


def _send_back(cs: dict, feedback: dict[int, str], user_id: str) -> str | None:
    """BK-5.3a: the items the manager gave feedback on go back to the knowledge agent, with what was drafted, for a
    new change set. Returns its run's id; the caller starts it once the review is saved."""
    keeper = next((a for a, r in agents().values() if "business_knowledge" in r.allowed_services), None)
    if keeper is None or not feedback:
        return None
    rows = {r["i"]: r for r in _review_rows(cs)}
    lines = []
    for i, text in sorted(feedback.items()):
        it = cs["items"][i]
        fields = "; ".join(f"{f['name']}: {f['shown']}" for f in rows[i]["fields"] if f["shown"])
        lines.append(f"- {it['op']} {it['collection']} \"{it['name']}\"" + (f" ({fields[:400]})" if fields else "")
                     + f". My feedback: {text}")
    return orchestrator.submit(prompts.load("change_feedback", items="\n".join(lines)), user_id, keeper.id)


@app.post("/knowledge/changes/{cs_id}/{how}")
async def decide_change_set(request: Request, cs_id: str, how: str):
    """BK-5.3 / BK-5.4: the manager (or an admin) applies, rejects or undoes a change set; applied from the review
    page, it leaves out the unticked items and takes the corrected values (BK-5.3a)."""
    user = require(request)
    form = await request.form()
    cs = business.change_set(cs_id)
    try:
        if how == "apply" and "reviewed" in form and cs is not None:
            keep, edits, feedback = _review_form(cs, form)
            run_id = _send_back(cs, feedback, user.id)  # a rejected prompt or a busy agent stops before anything
            try:
                business.apply(cs_id, user.id, keep, edits, feedback)
            except business.BusinessError:
                if run_id:
                    db.update("runs", {"id": run_id}, status="stopped", stop_reason="user_stop",
                              stop_detail="the review it came from wasn't saved", ended_at=db.now())
                raise
            if run_id:
                _start(run_id)
                return RedirectResponse(f"/runs/{run_id}/live", status_code=303)
        else:
            {"apply": business.apply, "reject": business.reject, "undo": business.undo}[how](cs_id, user.id)
    except KeyError:
        raise HTTPException(status_code=404)
    except (business.BusinessError, orchestrator.PromptRejected) as e:
        back = f"/knowledge/changes/{cs_id}" if "reviewed" in form else "/knowledge/business"
        return RedirectResponse(f"{back}?message={html.escape(str(e))}", status_code=303)
    return RedirectResponse(f"/knowledge/business?message={how}+done", status_code=303)


@app.get("/knowledge/new", response_class=HTMLResponse)
def knowledge_new(request: Request, type: str = "procedure"):
    user = require(request)
    return _edit_form(request, user, type_=type if type in TYPES else "procedure")


@app.get("/knowledge/{entry_id}/edit", response_class=HTMLResponse)
def knowledge_edit(request: Request, entry_id: str):
    user = require(request)
    hist = knowledge.history(entry_id)
    if not hist or hist[0]["user_id"] != user.id or hist[0]["deleted"]:
        raise HTTPException(status_code=404)
    entry = hist[0]
    spec = FormulaSpec(**entry["formula_spec"]) if entry["formula_spec"] else None
    return _edit_form(request, user, entry, entry["type"], spec=spec,
                      spec_json=spec.model_dump_json() if spec else "",
                      readable=knowledge.readable(spec) if spec else "")


@app.post("/knowledge/formula/preview", response_class=HTMLResponse)
async def formula_preview(request: Request):
    """UK-1.2: plain language -> structured expression, shown back readably with a worked example."""
    user = require(request)
    form = await request.form()
    entry = {"id": form.get("entry_id") or None, "name": form.get("name", ""), "content": form.get("content", ""),
             "site_tags": form.getlist("site_tags")}
    try:
        spec = await knowledge.build_formula(entry["content"], llm.TokenMeter(50_000))
        return _edit_form(request, user, entry, "formula", spec=spec, spec_json=spec.model_dump_json(),
                          readable=knowledge.readable(spec), example=knowledge.worked_example(spec))
    except (FormulaError, Exception) as e:
        return _edit_form(request, user, entry, "formula", error=f"Couldn't convert the formula: {e}")


@app.post("/knowledge/formula/test", response_class=HTMLResponse)
async def formula_test(request: Request):
    """UK-1.3: test a formula with sample inputs before saving. Computed by the deterministic engine."""
    user = require(request)
    form = await request.form()
    entry = {"id": form.get("entry_id") or None, "name": form.get("name", ""), "content": form.get("content", ""),
             "site_tags": form.getlist("site_tags")}
    spec = FormulaSpec.model_validate_json(form["spec_json"])
    values = {i.name: form.get(f"test_{i.name}", "") for i in spec.inputs}
    try:
        result = f"{spec.output} = {knowledge.evaluate(spec, values)}"
    except FormulaError as e:
        result = f"Error: {e}"
    return _edit_form(request, user, entry, "formula", spec=spec, spec_json=form["spec_json"],
                      readable=knowledge.readable(spec), test_values=values, test_result=result)


@app.post("/knowledge")
async def knowledge_save(request: Request):
    user = require(request)
    form = await request.form()
    type_ = form.get("type", "procedure")
    entry = {"id": form.get("entry_id") or None, "name": form.get("name", ""), "content": form.get("content", ""),
             "site_tags": form.getlist("site_tags")}
    spec = FormulaSpec.model_validate_json(form["spec_json"]) if form.get("spec_json") else None
    try:
        knowledge.save(user.id, entry["name"], type_, entry["site_tags"], entry["content"], spec, entry["id"])
    except (KnowledgeRejected, FormulaError) as e:
        # UK-1.5: rejected entries aren't saved, and the form isn't echoed back with the secret in it.
        return _edit_form(request, user, {**entry, "content": ""}, type_, error=str(e))
    return RedirectResponse("/knowledge", status_code=303)


@app.post("/knowledge/{entry_id}/delete")
def knowledge_delete(request: Request, entry_id: str):
    user = require(request)
    try:
        knowledge.delete(entry_id, user.id)
    except KnowledgeRejected:
        raise HTTPException(status_code=404)
    return RedirectResponse("/knowledge", status_code=303)


@app.get("/knowledge/{entry_id}/history", response_class=HTMLResponse)
def knowledge_history(request: Request, entry_id: str):
    """UK-1.4: every version stays viewable."""
    user = require(request)
    versions = knowledge.history(entry_id)
    if not versions or (versions[0]["user_id"] != user.id and user.role != "admin"):
        raise HTTPException(status_code=404)
    return render(request, "knowledge_history.html", user, versions=_with_readable(versions))


# --- 6. Admin ---------------------------------------------------------------------------------------------

@app.get("/admin", response_class=HTMLResponse)
def admin(request: Request, message: str = ""):
    user = require(request, "admin")
    return _admin_page(request, user, message=message)


@app.get("/admin/export")
def export_knowledge(request: Request):
    """BK-8.1: an admin downloads all knowledge and files as one zip."""
    require(request, "admin")
    from bta.knowledge import portable
    agent, _ = agent_and_role()
    name = f"knowledge-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    return Response(portable.export_zip(agent.customer_id), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/admin/import")
async def import_knowledge(request: Request, file: UploadFile = File(...)):
    """BK-8.2: an admin imports an export into an install with no knowledge or files yet."""
    require(request, "admin")
    from bta.knowledge import portable
    agent, _ = agent_and_role()
    try:
        result = portable.import_zip(await file.read(), agent.customer_id)
    except (portable.ImportRefused, zipfile.BadZipFile) as e:
        return RedirectResponse(f"/admin?message={quote('Nothing imported: ' + str(e))}", status_code=303)
    done = ", ".join(f"{n} {t.replace('_', ' ')}" for t, n in result["counts"].items())
    return RedirectResponse(f"/admin?message={quote('Imported ' + done)}", status_code=303)


def _admin_page(request: Request, user, message: str = "", link: str = ""):
    agent, role = agent_and_role()
    return render(request, "admin.html", user, agent=agent, role=role, profiles=site_profiles(),
                  killed=db.is_killed(agent.id), metrics=metrics.compute(),
                  agent_yaml=config_file_text("agent.yaml"), manager=users().get(agent.manager_id),
                  message=message, link=link, people=people.listing(agent.customer_id),
                  config_people=[u for u in users().values() if u.source == "config"])


@app.post("/admin/people/invite", response_class=HTMLResponse)
def people_invite(request: Request, name: str = Form(...), email: str = Form(...), role: str = Form("member")):
    """NF-1a: the link is shown once, in this response; only its hash is stored."""
    user = require(request, "admin")
    try:
        person, token = people.invite(agent_and_role()[0].customer_id, user, name, email, role)
    except people.PeopleError as e:
        return _admin_page(request, user, message=f"Not invited: {e}")
    return _admin_page(request, user, message=f"Invited {person['name']}. Send them this link; it works once, "
                                              f"for {people.INVITE_HOURS} hours.",
                       link=f"{str(request.base_url).rstrip('/')}/invite/{token}")


@app.post("/admin/people/{person_id}/reinvite", response_class=HTMLResponse)
def people_reinvite(request: Request, person_id: str):
    user = require(request, "admin")
    try:
        token = people.reinvite(person_id, user)
    except people.PeopleError as e:
        return _admin_page(request, user, message=f"Not done: {e}")
    return _admin_page(request, user, message="A new link; the old one no longer works.",
                       link=f"{str(request.base_url).rstrip('/')}/invite/{token}")


@app.post("/admin/people/{person_id}/deactivate")
def people_deactivate(request: Request, person_id: str):
    user = require(request, "admin")
    try:
        people.deactivate(person_id, user)
    except people.PeopleError as e:
        return RedirectResponse(f"/admin?message={quote('Not done: ' + str(e))}", status_code=303)
    return RedirectResponse(f"/admin?message={quote('Deactivated: they are signed out everywhere')}", status_code=303)


@app.post("/admin/kill")
def kill_switch(request: Request, engage: str = Form(...)):
    """GA-3.7: an admin can stop all runs for an agent immediately."""
    user = require(request, "admin")
    on = engage == "on"
    for agent, _ in agents().values():  # the stop switch stops every agent, the coordinator included
        db.set_killed(agent.id, on, user.id)
        if on:
            db.execute("UPDATE runs SET stop_requested = 1 WHERE agent_id = ? AND status IN ('queued', 'running')",
                       agent.id)
    return RedirectResponse("/admin", status_code=303)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if exc.status_code == 303:
        return RedirectResponse(exc.headers["Location"], status_code=303)
    user = current_user(request)
    return render(request, "error.html", user, status_code=exc.status_code, status=exc.status_code, detail=exc.detail)


@app.get("/healthz")
def healthz():
    return {"ok": True}


def as_json(value) -> str:
    return json.dumps(value, indent=2, default=str)


templates.env.filters["as_json"] = as_json
templates.env.filters["dt"] = lambda ts: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else ""
