"""Scheduled tasks: a task in the requester's words, run by the coordinator on a cadence (daily, weekly or monthly, at
a time of day in the requester's time zone). The server checks every half minute for schedules that are due and
starts each as a run under the person who scheduled it.

One browser profile runs one task at a time, so a schedule that comes due while the agent is busy waits and starts
when the agent is free; slots that pass while it waits run once, not once each."""

import calendar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bta import db

CADENCES = ("daily", "weekly", "monthly")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class ScheduleError(ValueError):
    pass


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        raise ScheduleError(f"unknown time zone {name!r}")


def _clock(at: str) -> tuple[int, int]:
    try:
        h, m = (int(x) for x in str(at).split(":"))
    except ValueError:
        raise ScheduleError(f"a time of day is HH:MM, not {at!r}")
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ScheduleError(f"a time of day is HH:MM, not {at!r}")
    return h, m


def next_time(cadence: str, at: str, after: float, tz: str = "UTC", weekday: int = 0, monthday: int = 1) -> float:
    """The first slot strictly after `after` (a timestamp). Weekday 0 is Monday. A month day past the month's end
    (31 in April) is the month's last day."""
    if cadence not in CADENCES:
        raise ScheduleError(f"a cadence is one of {', '.join(CADENCES)}")
    zone, (h, m) = _zone(tz), _clock(at)
    start = datetime.fromtimestamp(after, zone)
    if cadence == "daily":
        slot = start.replace(hour=h, minute=m, second=0, microsecond=0)
        while slot.timestamp() <= after:
            slot = (slot + timedelta(days=1)).replace(hour=h, minute=m)
        return slot.timestamp()
    if cadence == "weekly":
        if not 0 <= weekday <= 6:
            raise ScheduleError("a weekday is 0 (Monday) to 6 (Sunday)")
        day = start.date() + timedelta(days=(weekday - start.weekday()) % 7)
        while True:
            slot = datetime(day.year, day.month, day.day, h, m, tzinfo=zone)
            if slot.timestamp() > after:
                return slot.timestamp()
            day += timedelta(days=7)
    if not 1 <= monthday <= 31:
        raise ScheduleError("a day of the month is 1 to 31")
    year, month = start.year, start.month
    while True:
        day = min(monthday, calendar.monthrange(year, month)[1])
        slot = datetime(year, month, day, h, m, tzinfo=zone)
        if slot.timestamp() > after:
            return slot.timestamp()
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def describe(s: dict) -> str:
    """The cadence in words: "Every day at 08:00", "Every Monday at 08:00", "On day 1 of every month at 08:00"."""
    tz = s.get("timezone") or "UTC"
    if s["cadence"] == "daily":
        when = "Every day"
    elif s["cadence"] == "weekly":
        when = f"Every {WEEKDAYS[s['weekday'] or 0]}"
    else:
        when = "On the last day of every month" if (s["monthday"] or 1) >= 31 \
            else f"On day {s['monthday']} of every month"
    return f"{when} at {s['at_time']} ({tz})"


def create(user_id: str, prompt: str, cadence: str, at: str, tz: str = "UTC", weekday: int = 0, monthday: int = 1,
           hold_writes: bool = False, now: float | None = None) -> str:
    """A new schedule, active, its first run at the next slot. The task is screened as a run's prompt would be."""
    from bta.coordinator import catalog
    from bta.engine import orchestrator
    prompt = (prompt or "").strip()
    if not prompt:
        raise ScheduleError("say what the task is")
    orchestrator.screen(prompt, catalog.load().agent_id)  # the same refusals as a run, before it's stored
    now = db.now() if now is None else now
    first = next_time(cadence, at, now, tz, weekday, monthday)
    sid = db.new_id()
    db.execute("INSERT INTO schedules (id, user_id, prompt, cadence, at_time, weekday, monthday, timezone, hold_writes, "
               "active, next_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
               sid, user_id, prompt, cadence, at, weekday, monthday, tz or "UTC", int(hold_writes), first, now)
    return sid


def get(sid: str) -> dict | None:
    return db.one("SELECT * FROM schedules WHERE id = ?", sid)


def listed(user_id: str | None = None) -> list[dict]:
    """Every schedule (user_id None), or one person's, each with its last few runs."""
    rows = db.query("SELECT * FROM schedules" + (" WHERE user_id = ?" if user_id else "") + " ORDER BY created_at",
                    *([user_id] if user_id else []))
    for s in rows:
        s["when"] = describe(s)
        s["next_local"] = datetime.fromtimestamp(s["next_at"], _zone(s["timezone"])).strftime("%a %b %-d, %H:%M") \
            if s["active"] and s["next_at"] else ""
        s["runs"] = db.query("SELECT id, status, created_at FROM runs WHERE json_extract(flags, '$.schedule_id') = ? "
                             "ORDER BY created_at DESC LIMIT 5", s["id"])
    return rows


def set_active(sid: str, active: bool, now: float | None = None) -> None:
    """Paused, a schedule starts nothing; resumed, it starts at its next slot from now (missed ones aren't made up)."""
    s = get(sid)
    if s is None:
        raise ScheduleError("no such schedule")
    now = db.now() if now is None else now
    nxt = next_time(s["cadence"], s["at_time"], now, s["timezone"], s["weekday"], s["monthday"]) if active else None
    db.update("schedules", {"id": sid}, active=int(active), next_at=nxt)


def delete(sid: str) -> None:
    db.execute("DELETE FROM schedules WHERE id = ?", sid)


def start_due(now: float | None = None) -> list[str]:
    """Starts a run for each active schedule whose time has come, oldest due first, and moves it to its next slot.
    While the agent is busy, due schedules wait. Returns the new runs' ids, for the caller to execute."""
    from bta.coordinator import catalog, loop
    from bta.engine import orchestrator
    now = db.now() if now is None else now
    started = []
    for s in db.query("SELECT * FROM schedules WHERE active = 1 AND next_at <= ? ORDER BY next_at", now):
        try:
            orchestrator._ensure_idle(catalog.load().agent_id)
        except orchestrator.PromptRejected:
            break  # busy: it starts when the agent is free
        nxt = next_time(s["cadence"], s["at_time"], now, s["timezone"], s["weekday"], s["monthday"])
        try:
            run_id = loop.submit(s["prompt"], s["user_id"], hold_writes=bool(s["hold_writes"]))
        except orchestrator.PromptRejected as e:
            db.update("schedules", {"id": s["id"]}, next_at=nxt, last_error=str(e)[:300])
            continue
        run = db.get_run(run_id)
        db.update("runs", {"id": run_id}, flags={**(run["flags"] or {}), "schedule_id": s["id"]})
        db.update("schedules", {"id": s["id"]}, next_at=nxt, last_run_id=run_id, last_error=None)
        started.append(run_id)
    return started
