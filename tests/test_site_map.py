"""SP-1.8: a site's layout is learned in code while runs work on it: structure only, never page content."""

from bta.browser import site_map
from bta.config import agent_and_role, site_profiles
from bta.engine import planner
from tests.test_engine import engine, run  # noqa: F401  (engine is a fixture)
from tests.test_engine import charge_plan


def test_SP_1_8_a_page_address_keeps_its_shape_not_its_record():
    assert site_map.path_of("https://x.example.test/leases/12345/view?id=987&tab=pay") == \
        "x.example.test/leases/*/view?id=*&tab=*"
    assert site_map.path_of("https://x.example.test/a/" + "k" * 40) == "x.example.test/a/*"


def test_SP_1_8_menus_pages_and_reads_are_kept_as_structure():
    site_map.record_page("c1", "s1", "run-1", "https://x.example.test/home",
                         menu=[{"label": "Tenants", "href": "/tenants"}, {"label": "Pay 12 Main St", "href": "/p/1"}])
    site_map.record_page("c1", "s1", "run-2", "https://x.example.test/tenants/77", reached_by="Tenants")
    site_map.record_read("c1", "s1", "run-2", "https://x.example.test/tenants/77", "each tenant's lease dates")
    m = site_map.summary("c1", "s1")
    assert m["menus"] == [{"label": "Tenants", "to": "x.example.test/tenants"}]  # "Pay 12 Main St" holds a value
    page = next(p for p in m["pages"] if p["page"] == "x.example.test/tenants/*")
    assert page["reached_by"] == ["Tenants"] and page["read_there"] == ["each tenant's lease dates"]
    assert set(m["seen_by_runs"]) == {"run-1", "run-2"}
    assert site_map.summary("c1", "other") is None and site_map.summary("c2", "s1") is None  # per site and customer


def test_SP_1_8_SP_1_8a_the_planner_sees_the_map_or_that_there_is_none():
    _, role = agent_and_role()
    site = next(iter(role.allowed_sites))
    text = planner.build_user_message("p", role, site_profiles(), [], maps={site: None})
    assert "none yet: no run has used this site" in text
    text = planner.build_user_message("p", role, site_profiles(), [], maps={site: {"menus": [{"label": "Tenants"}]}})
    assert '"label": "Tenants"' in text


def test_SP_1_8_a_run_learns_the_layout_of_the_site_it_works_on(engine):
    engine.llm.responses["Plan"] = charge_plan()
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    agent, _ = agent_and_role()
    learned = site_map.summary(agent.customer_id, "billing")
    assert learned and learned["pages"] or learned["menus"]
