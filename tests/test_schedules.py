from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from bta import db
from bta.coordinator import schedules

NY = ZoneInfo("America/New_York")


def _ts(*a, tz=NY) -> float:
    return datetime(*a, tzinfo=tz).timestamp()


def test_CO_8_1_the_next_slot_for_each_cadence_in_the_requesters_time_zone():
    nt = schedules.next_time
    tz = "America/New_York"
    # daily: later today, or tomorrow once today's time has passed
    assert nt("daily", "08:00", _ts(2026, 3, 2, 7, 0), tz) == _ts(2026, 3, 2, 8, 0)
    assert nt("daily", "08:00", _ts(2026, 3, 2, 8, 0), tz) == _ts(2026, 3, 3, 8, 0)
    # the same wall-clock time across a daylight-saving change
    assert nt("daily", "08:00", _ts(2026, 3, 7, 9, 0), tz) == _ts(2026, 3, 8, 8, 0)
    # weekly: 0 is Monday; 2026-03-02 is a Monday
    assert nt("weekly", "08:00", _ts(2026, 3, 2, 9, 0), tz, weekday=0) == _ts(2026, 3, 9, 8, 0)
    assert nt("weekly", "08:00", _ts(2026, 3, 2, 9, 0), tz, weekday=4) == _ts(2026, 3, 6, 8, 0)
    # monthly: a day past the month's end is its last day
    assert nt("monthly", "06:30", _ts(2026, 1, 31, 7, 0), tz, monthday=31) == _ts(2026, 2, 28, 6, 30)
    assert nt("monthly", "06:30", _ts(2026, 12, 15, 7, 0), tz, monthday=1) == _ts(2027, 1, 1, 6, 30)
    for bad in (dict(cadence="hourly", at="08:00"), dict(cadence="daily", at="25:00"),
                dict(cadence="daily", at="8am"), dict(cadence="weekly", at="08:00", weekday=7)):
        with pytest.raises(schedules.ScheduleError):
            nt(bad["cadence"], bad["at"], 0, tz, weekday=bad.get("weekday", 0))
    with pytest.raises(schedules.ScheduleError):
        nt("daily", "08:00", 0, "Mars/Olympus")


def test_CO_8_2_a_due_schedule_starts_one_run_as_its_requester_and_moves_to_its_next_slot():
    db.init()
    t0 = _ts(2026, 3, 2, 7, 0)
    sid = schedules.create("alice", "a task", "daily", "08:00", "America/New_York", hold_writes=True, now=t0)
    assert schedules.start_due(_ts(2026, 3, 2, 7, 59)) == []
    # the server was down for two days: the missed slots run once, not once each
    [run_id] = schedules.start_due(_ts(2026, 3, 4, 8, 30))
    run = db.get_run(run_id)
    assert run["user_id"] == "alice" and run["prompt"] == "a task" and run["status"] == "queued"
    assert run["flags"]["schedule_id"] == sid and run["flags"]["hold_writes"] is True
    s = schedules.get(sid)
    assert s["last_run_id"] == run_id and s["next_at"] == _ts(2026, 3, 5, 8, 0)
    assert [r["id"] for r in schedules.listed("alice")[0]["runs"]] == [run_id]


def test_CO_8_3_a_due_schedule_waits_while_the_agent_is_busy_and_a_paused_one_starts_nothing():
    db.init()
    t0 = _ts(2026, 3, 2, 7, 0)
    first = schedules.create("alice", "task one", "daily", "08:00", "America/New_York", now=t0)
    second = schedules.create("alice", "task two", "daily", "08:00", "America/New_York", now=t0)
    [run_id] = schedules.start_due(_ts(2026, 3, 2, 8, 0))  # one run at a time: the second waits
    assert schedules.get(first)["last_run_id"] == run_id and schedules.get(second)["last_run_id"] is None
    assert schedules.start_due(_ts(2026, 3, 2, 8, 1)) == []  # still busy
    db.update("runs", {"id": run_id}, status="completed")
    [later] = schedules.start_due(_ts(2026, 3, 2, 9, 0))
    assert schedules.get(second)["last_run_id"] == later
    db.update("runs", {"id": later}, status="completed")
    schedules.set_active(first, False, now=_ts(2026, 3, 2, 9, 0))
    schedules.set_active(second, False, now=_ts(2026, 3, 2, 9, 0))
    assert schedules.start_due(_ts(2026, 3, 9, 9, 0)) == []
    schedules.set_active(first, True, now=_ts(2026, 3, 9, 9, 0))  # resumed: from its next slot, no catching up
    assert schedules.get(first)["next_at"] == _ts(2026, 3, 10, 8, 0)


def test_CO_8_4_the_schedules_page_creates_pauses_and_deletes_and_only_the_owner_or_an_admin_may():
    from fastapi.testclient import TestClient

    from bta.web import app as web
    from tests.test_security import login
    db.init()
    with TestClient(web.app) as c:
        login(c, "alice", "dev-alice")
        r = c.post("/schedules", data={"prompt": "Send the weekly summary", "cadence": "weekly", "at_time": "09:15",
                                       "weekday": "2", "timezone": "America/New_York"}, follow_redirects=False)
        assert r.status_code == 303
        page = c.get("/schedules").text
        assert "Send the weekly summary" in page and "Every Wednesday at 09:15 (America/New_York)" in page
        [s] = schedules.listed("alice")
        bad = c.post("/schedules", data={"prompt": "x", "cadence": "daily", "at_time": "99:00"})
        assert bad.status_code == 400 and "HH:MM" in bad.text
        login(c, "mgr", "dev-mgr")
        assert "Send the weekly summary" not in c.get("/schedules").text
        assert c.post(f"/schedules/{s['id']}/delete", follow_redirects=False).status_code == 404
        login(c, "alice", "dev-alice")
        assert c.post(f"/schedules/{s['id']}/pause", follow_redirects=False).status_code == 303
        assert schedules.get(s["id"])["active"] == 0 and schedules.get(s["id"])["next_at"] is None
        assert c.post(f"/schedules/{s['id']}/resume", follow_redirects=False).status_code == 303
        assert schedules.get(s["id"])["active"] == 1
        login(c, "admin", "dev-admin")
        assert c.post(f"/schedules/{s['id']}/delete", follow_redirects=False).status_code == 303
        assert schedules.get(s["id"]) is None
