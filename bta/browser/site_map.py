"""SP-1.8: a site's layout, learned in code while runs work on it: the navigation menus seen on each page, the pages
opened and the label followed to reach each, and what was read there. Structure only, never page content.

The map is data per customer and site, citing the runs that saw each entry. It informs where the planner and the
brief choose to read (TE-1.5a); it never changes a guardrail (markers, domains and permissions come from the profile).
"""

import json
import re
from urllib.parse import parse_qsl, urlsplit

from bta import db
from bta.safety.sensitive import scrub

# The links in a page's navigation (menus, side bars, tab strips), as label and address. Labels only: long text,
# text with digits (an address, an amount) or an @ (an email) is left out, so record values don't become structure.
NAV_LINKS_JS = """() => {
  const out = [], seen = new Set();
  const roots = document.querySelectorAll('nav, aside, header, [role=navigation], [role=tablist], [role=menubar]');
  for (const root of roots) {
    for (const el of root.querySelectorAll('a[href], [role=tab], [role=menuitem], button')) {
      const label = (el.innerText || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
      if (!label || label.length > 40 || /[0-9@]/.test(label) || seen.has(label)) continue;
      seen.add(label);
      out.push({label, href: el.getAttribute('href') || ''});
      if (out.length >= 60) return JSON.stringify(out);
    }
  }
  return JSON.stringify(out);
}"""

MAX_READS_PER_PAGE = 5
MAX_PAGES_SHOWN = 40


def path_of(url: str) -> str:
    """A page's address with record ids and query values replaced, so one entry covers every record's page."""
    u = urlsplit(url or "")
    if not u.netloc:
        return ""
    segments = ["*" if re.search(r"\d", seg) or len(seg) > 30 else seg for seg in u.path.split("/")]
    keys = sorted({k for k, _ in parse_qsl(u.query, keep_blank_values=True)})
    return u.netloc + "/".join(segments) + ("?" + "&".join(f"{k}=*" for k in keys) if keys else "")


def _entry(customer_id: str, site_id: str, path: str) -> dict:
    row = db.one("SELECT data FROM site_map WHERE customer_id = ? AND site_id = ? AND path = ?",
                 customer_id, site_id, path)
    return json.loads(row["data"]) if row else {}


def _save(customer_id: str, site_id: str, path: str, data: dict, run_id: str) -> None:
    db.execute("INSERT INTO site_map (customer_id, site_id, path, data, first_run, last_run, seen_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (customer_id, site_id, path) DO UPDATE SET "
               "data = excluded.data, last_run = excluded.last_run, seen_at = excluded.seen_at",
               customer_id, site_id, path, json.dumps(data), run_id, run_id, db.now())


def record_page(customer_id: str, site_id: str, run_id: str, url: str, title: str = "", reached_by: str = "",
                menu: list[dict] | None = None) -> None:
    path = path_of(url)
    if not path:
        return
    data = _entry(customer_id, site_id, path)
    if title and not re.search(r"[0-9@]", title):
        data["title"] = scrub(title)[:80]
    if reached_by and not re.search(r"[0-9@]", reached_by):
        data.setdefault("reached_by", [])
        if reached_by not in data["reached_by"]:
            data["reached_by"] = (data["reached_by"] + [scrub(reached_by)[:40]])[-3:]
    if menu:
        data["menu"] = [{"label": scrub(m["label"])[:40], "to": path_of(_absolute(url, m.get("href", "")))}
                        for m in menu if m.get("label") and not re.search(r"[0-9@]", m["label"])][:60]
    _save(customer_id, site_id, path, data, run_id)


def record_read(customer_id: str, site_id: str, run_id: str, url: str, query: str) -> None:
    """What the agent read on a page: its own extract query (its words, not the page's)."""
    path = path_of(url)
    if not path or not query:
        return
    data = _entry(customer_id, site_id, path)
    reads = [r for r in data.get("read_there", []) if r != query[:160]]
    data["read_there"] = (reads + [scrub(query)[:160]])[-MAX_READS_PER_PAGE:]
    _save(customer_id, site_id, path, data, run_id)


SITE_WIDE = "(whole site)"
MAX_NOTES_PER_PAGE = 8


def add_note(customer_id: str, site_id: str, url: str, note: str, run_id: str | None) -> None:
    """BK-9.3: how a site works, as an agent noted it while working (the knowledge inbox), kept on the page it was
    seen on (or the whole site) with the run that saw it. Data for planning, never a guardrail or a permission."""
    path = path_of(url) or SITE_WIDE
    data = _entry(customer_id, site_id, path)
    text = scrub(note).strip()[:300]
    kept = [n for n in data.get("notes", []) if n["note"].strip().lower() != text.lower()]
    data["notes"] = (kept + [{"note": text, "run": run_id}])[-MAX_NOTES_PER_PAGE:]
    _save(customer_id, site_id, path, data, run_id or "")


def notes(customer_id: str, site_id: str) -> list[str]:
    """What runs noted about the site (BK-9.3), with the page each is about."""
    rows = db.query("SELECT path, data FROM site_map WHERE customer_id = ? AND site_id = ? ORDER BY seen_at DESC",
                    customer_id, site_id)
    return [f"{n['note']} ({'whole site' if r['path'] == SITE_WIDE else r['path']})"
            for r in rows for n in json.loads(r["data"]).get("notes", [])][:30]


def _absolute(page_url: str, href: str) -> str:
    if not href or href.startswith(("javascript:", "#")):
        return ""
    if href.startswith("http"):
        return href
    u = urlsplit(page_url)
    return f"{u.scheme}://{u.netloc}{href if href.startswith('/') else '/' + href}"


def summary(customer_id: str, site_id: str) -> dict | None:
    """What the planner and the brief see: the menus (once each) and the pages with how they were reached and what
    was read there, most recently seen first. None when no run has used the site yet (SP-1.8a)."""
    rows = db.query("SELECT path, data, last_run, seen_at FROM site_map WHERE customer_id = ? AND site_id = ? "
                    "ORDER BY seen_at DESC", customer_id, site_id)
    if not rows:
        return None
    menus: dict[str, str] = {}
    pages = []
    for r in rows:
        d = json.loads(r["data"])
        for m in d.get("menu", []):
            menus.setdefault(m["label"], m["to"])
        page = {k: d[k] for k in ("title", "reached_by", "read_there") if d.get(k)}
        if d.get("notes"):
            page["notes"] = [n["note"] for n in d["notes"]]
        if page:
            pages.append({"page": r["path"], **page})
    return {"menus": [{"label": k, "to": v} for k, v in menus.items()][:80], "pages": pages[:MAX_PAGES_SHOWN],
            "seen_by_runs": sorted({r["last_run"] for r in rows})[-5:]}
