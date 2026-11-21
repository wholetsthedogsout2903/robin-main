"""BK-8: exporting a customer's knowledge and files, and importing them into an empty install.

Opaque values only (the neutral test pack); the "other install" is the same test install emptied in between.
"""

import io
import json
import zipfile

import pytest

from bta import db
from bta.accounts import credentials
from bta.config import agent_and_role
from bta.knowledge import business, portable
from bta.knowledge import user as user_knowledge
from bta.tools import files

CUSTOMER = "default"


def _fill() -> dict:
    """Records with history (an applied change and an update), a user entry, a stored file and a saved login."""
    cs, issues = business.draft(CUSTOMER, [business.Change(op="add", collection="place", fields={"name": "P-1"}),
                                           business.Change(op="add", collection="account", fields={
                                               "provider": "X", "reference": "R-1", "number": "1234567890"})],
                                "mgr", None, {"source": "test"})
    assert not issues
    ids = business.apply(cs, "mgr")
    cs2, _ = business.draft(CUSTOMER, [business.Change(op="update", collection="place", record=ids[0],
                                                       fields={"name": "P-1b"})], "mgr", None, {"source": "test"})
    business.apply(cs2, "mgr")
    user_knowledge.save("alice", "entry-1", "note", [], "opaque content")
    f = files.add_bytes(CUSTOMER, "list.csv", b"a,b\n1,2\n", "admin")
    agent, _ = agent_and_role()
    credentials.save(agent.id, "site-x", "user-x", "fake-pass-123", None, "store", "test")
    return {"place": ids[0], "file": f}


def _empty() -> None:
    for table in portable.TABLES:
        db.execute(f"DELETE FROM {table}")
    for p in files._dir(CUSTOMER).iterdir():
        p.unlink()


def test_BK_8_export_then_import_restores_knowledge_history_and_files():
    made = _fill()
    blob = portable.export_zip(CUSTOMER)
    before = {t: portable._rows(t, CUSTOMER) for t in portable.TABLES}
    _empty()

    result = portable.import_zip(blob, CUSTOMER)

    assert result["counts"]["business_records"] == len(before["business_records"]) == 3  # every version came back
    for table in ("knowledge", "business_records", "knowledge_proposals", "change_sets"):
        assert portable._rows(table, CUSTOMER) == before[table]
    assert [v["fields"]["name"] for v in business.history(made["place"])] == ["P-1b", "P-1"]  # newest first
    f = files.resolve(CUSTOMER, "list.csv")
    assert files.read(f) == b"a,b\n1,2\n" and f["id"] == made["file"]["id"]


def test_BK_8_1_CR_1_4_an_export_never_holds_logins_or_secrets():
    _fill()
    blob = portable.export_zip(CUSTOMER)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        text = b"".join(z.read(n) for n in names)
    assert b"fake-pass-123" not in text and b"user-x" not in text
    assert not any(n.startswith(("credential", "connected", "channel", "runs", "secrets")) for n in names)


def test_BK_8_2_import_goes_only_into_an_empty_install():
    _fill()
    blob = portable.export_zip(CUSTOMER)
    count = len(portable._rows("business_records", CUSTOMER))
    with pytest.raises(portable.ImportRefused, match="empty install"):
        portable.import_zip(blob, CUSTOMER)
    assert len(portable._rows("business_records", CUSTOMER)) == count  # nothing merged


def _tampered(blob: bytes, change) -> bytes:
    src, out = zipfile.ZipFile(io.BytesIO(blob)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in src.namelist():
            z.writestr(n, change(n, src.read(n)))
    return out.getvalue()


@pytest.mark.parametrize("change, refused", [
    (lambda n, b: b"changed" if n.startswith("files/") else b, "damaged"),
    (lambda n, b: json.dumps({**json.loads(b), "pack_version": 999}).encode() if n == "manifest.json" else b, "newer"),
    (lambda n, b: json.dumps({**json.loads(b), "pack": "other"}).encode() if n == "manifest.json" else b, "pack"),
    (lambda n, b: b.replace(b'"place"', b'"unknown"') if n == "business_records.json" else b, "collections"),
])
def test_BK_8_2_a_damaged_or_mismatched_export_imports_nothing(change, refused):
    _fill()
    blob = _tampered(portable.export_zip(CUSTOMER), change)
    _empty()
    with pytest.raises(portable.ImportRefused, match=refused):
        portable.import_zip(blob, CUSTOMER)
    assert not any(portable._rows(t, CUSTOMER) for t in portable.TABLES)
    assert not list(files._dir(CUSTOMER).iterdir())


def test_BK_8_2_a_failed_write_leaves_nothing_behind(monkeypatch):
    _fill()
    blob = portable.export_zip(CUSTOMER)
    _empty()
    data = json.loads(zipfile.ZipFile(io.BytesIO(blob)).read("change_sets.json"))
    data.append(dict(data[0]))  # a duplicate id fails the insert after other rows were written
    blob = _tampered(blob, lambda n, b: json.dumps(data).encode() if n == "change_sets.json" else b)
    with pytest.raises(Exception):
        portable.import_zip(blob, CUSTOMER)
    assert not any(portable._rows(t, CUSTOMER) for t in portable.TABLES)
    assert not list(files._dir(CUSTOMER).iterdir())


def test_BK_8_the_admin_screen_downloads_and_imports(monkeypatch):
    from fastapi.testclient import TestClient
    from bta.web import app as web
    _fill()
    client = TestClient(web.app)
    monkeypatch.setattr(web, "current_user", lambda request: web.users()["alice"])
    assert client.get("/admin/export", follow_redirects=False).status_code == 403  # admins only
    monkeypatch.setattr(web, "current_user", lambda request: web.users()["admin"])
    r = client.get("/admin/export")
    assert r.headers["content-type"] == "application/zip"
    _empty()
    r = client.post("/admin/import", files={"file": ("k.zip", r.content, "application/zip")}, follow_redirects=False)
    assert "Imported" in r.headers["location"]
    assert files.resolve(CUSTOMER, "list.csv")


def test_FS_1_2_a_file_changed_outside_the_app_is_exported_as_it_is_and_named():
    made = _fill()
    from pathlib import Path
    Path(files.get(made["file"]["id"])["path"]).write_bytes(b"edited elsewhere\n")
    blob = portable.export_zip(CUSTOMER)
    assert portable.manifest(blob)["changed_since_stored"] == ["list.csv"]
    _empty()
    portable.import_zip(blob, CUSTOMER)  # the export's own checksum still guards the trip
    assert files.read(files.resolve(CUSTOMER, "list.csv")) == b"edited elsewhere\n"
