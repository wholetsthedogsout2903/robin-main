"""SP-2.2 to SP-2.6: routes kept by kind of goal, filed when a run ends, and a sign-in checked in general terms."""

import asyncio
import json

from bta import db
from bta.browser import routes


def _sub(status, goal_kind="a utility bill for an address", report=None, site="bsaonline"):
    return {"status": status, "brief": {"site_id": site, "goal_kind": goal_kind}, "report": report or {}}


READ = {"actions": [{"verb": "click", "text": "Utility Billing", "page": "bsaonline.com/x"},
                    {"verb": "type", "text": "9537 McDougall", "field": "Address", "page": "bsaonline.com/search"},
                    {"verb": "click", "text": "Go to Record", "page": "bsaonline.com/search"}]}


def test_SP_2_3_a_route_that_reached_its_result_is_filed_after_the_run_without_values():
    db.init()
    assert routes.file_run("c1", "run1", [_sub("done", report=READ)]) == 1
    r = routes.current("c1", "bsaonline", "A utility bill  for an address")  # kinds match however they're spaced
    assert r and r["state"] == "current"
    assert "type into Address" in r["steps"] and "9537" not in r["steps"]  # a typed value is never kept
    routes.file_run("c1", "run2", [_sub("done", report=READ)])  # the same steps again add the run
    assert len(json.loads(routes.current("c1", "bsaonline", "a utility bill for an address")["runs"])) == 2
    # nothing is filed for a subagent with no kind of goal, or one that didn't get there
    assert routes.file_run("c1", "run3", [_sub("done", goal_kind=""), _sub("not_done", report=READ)]) == 0


def test_SP_2_3_a_handed_route_that_broke_is_marked_stale_and_the_new_one_replaces_it():
    db.init()
    routes.file_run("c1", "run1", [_sub("done", report=READ)])
    old = routes.current("c1", "bsaonline", "a utility bill for an address")
    # a subagent handed it couldn't follow it and stopped: stale, with where it broke
    routes.file_run("c1", "run2", [_sub("blocked", report={"route_handed": old["id"],
                                                           "route_broke": "no 'Utility Billing' under Services"})])
    shown = routes.listing("c1", "bsaonline")
    assert shown[0]["state"] == "stale" and "Utility Billing" in shown[0]["broke_at"] and "run2" in shown[0]["broke_at"]
    assert routes.current("c1", "bsaonline", "a utility bill for an address") is None
    # the next one found another way: it's current, and the stale one is replaced by it
    new = {"actions": [{"verb": "click", "text": "Pay a Bill", "page": "bsaonline.com/"}]}
    routes.file_run("c1", "run3", [_sub("done", report={**new, "route_handed": None})])
    cur = routes.current("c1", "bsaonline", "a utility bill for an address")
    assert '"Pay a Bill"' in cur["steps"]
    assert db.one("SELECT state, replaced_by FROM site_routes WHERE id = ?", old["id"]) == \
        {"state": "replaced", "replaced_by": cur["id"]}


def test_SP_2_6_a_redesigned_site_without_the_profiles_marker_still_counts_as_signed_in(sandbox, seeded_credentials,
                                                                                         make_ctx):
    from test_engine import _login
    sandbox.STATE["scenario"] = {"redesigned": True}  # the profile's #user-menu is gone; a Sign Out link is there
    ctx, err, _ = asyncio.run(_login(make_ctx, "ledger"))
    assert err is None, err


def test_SP_2_6_a_sign_in_that_cant_be_confirmed_says_what_it_saw():
    from types import SimpleNamespace

    from bta.browser import login

    async def page_text():
        return {"text": "We're conducting system maintenance. We estimate to be back online by 6:00 a.m."}
    ctx = SimpleNamespace(runtime=SimpleNamespace(page_text=page_text), flags={})
    assert asyncio.run(login._what_was_seen(ctx)) == "site_down_for_maintenance"

    async def blank():
        return {"text": "Welcome"}
    ctx = SimpleNamespace(runtime=SimpleNamespace(page_text=blank), flags={"sign_in_report": "the page was not found"})
    assert asyncio.run(login._what_was_seen(ctx)) == "sign_in_page_not_found"
    ctx.flags = {}
    assert asyncio.run(login._what_was_seen(ctx)) == "sign_in_not_confirmed"


def test_SP_2_6_a_session_is_checked_first_where_it_was_last_confirmed():
    from types import SimpleNamespace

    from bta.browser import login
    from bta.config import agent_and_role, site_profiles
    db.init()
    agent, _ = agent_and_role()
    site = site_profiles()["ledger"]
    ctx = SimpleNamespace(agent=agent, flags={})
    assert login._known_pages(ctx, site) == [site.login_config.check_url, site.base_url]
    # a past run confirmed it on the account page: kept in the site map, checked before the profile's pages
    routes.file(agent.customer_id, "ledger", login.SIGNED_IN_PAGE, "run1", "open http://ledger.localhost/account", True)
    assert login._known_pages(ctx, site)[0] == "http://ledger.localhost/account"
    # this run confirmed it on another page: that comes first
    login._remember_page(ctx, site, site.base_url.rstrip("/") + "/invoices?page=2#top")
    assert login._known_pages(ctx, site)[:2] == [site.base_url.rstrip("/") + "/invoices?page=2",
                                                 "http://ledger.localhost/account"]
    login._remember_page(ctx, site, "https://elsewhere.example.com/home")  # never a page off the site's domains
    assert ctx.flags["signed_in_pages"]["ledger"] == site.base_url.rstrip("/") + "/invoices?page=2"


def test_SP_2_6_the_signed_in_page_is_the_sign_in_codes_own_and_never_a_briefs_kind():
    db.init()
    routes.file("c1", "dte", routes.SIGNED_IN_PAGE, "run1", "open https://dte.example.com/account", True)
    assert routes.listing("c1", "dte") == []  # the coordinator doesn't see it, so it can't brief a goal with it
    assert routes.file_run("c1", "run2", [_sub("done", goal_kind="Signed-in page", report=READ, site="dte")]) == 0
    assert routes.current("c1", "dte", routes.SIGNED_IN_PAGE)["steps"] == "open https://dte.example.com/account"
