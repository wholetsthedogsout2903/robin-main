"""BK-8: a customer's knowledge and files as one zip, to download and to import into another install.

In: user knowledge entries, business records, proposals and change sets (every version, so history and undo come
along), and the file store with each file's checksum. Out: logins, secrets, connected accounts, channels and runs
(CR-1.4): those are set up again where the knowledge goes. The zip holds account numbers in full, as the records do.
"""

import hashlib
import io
import json
import zipfile
from pathlib import Path

from bta import db
from bta.config import industry_pack, users
from bta.tools import files

FORMAT = 1
# Table, and how its rows are picked for a customer. User knowledge belongs to the install's users (doc 08).
TABLES = {
    "knowledge": "SELECT * FROM knowledge ORDER BY id, version",
    "business_records": "SELECT * FROM business_records WHERE customer_id = ? ORDER BY id, version",
    "knowledge_proposals": "SELECT * FROM knowledge_proposals WHERE customer_id = ? ORDER BY created_at",
    "lessons": "SELECT * FROM lessons WHERE customer_id = ? ORDER BY created_at",  # BK-9.1
    "run_memory": "SELECT * FROM run_memory WHERE customer_id = ? ORDER BY created_at",  # BK-9.5
    "change_sets": "SELECT * FROM change_sets WHERE customer_id = ? ORDER BY created_at",
    "files": "SELECT * FROM files WHERE customer_id = ? ORDER BY created_at",
}


class ImportRefused(Exception):
    pass


def _rows(table: str, customer_id: str) -> list[dict]:
    sql = TABLES[table]
    return db.query(sql, customer_id) if "?" in sql else db.query(sql)


def export_zip(customer_id: str) -> bytes:
    """BK-8.1: everything in TABLES for the customer, plus each stored file's bytes."""
    pack = industry_pack()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        counts, changed = {}, []
        for table in TABLES:
            rows = _rows(table, customer_id)
            if table == "files":
                for f in rows:
                    data = files.read(f)
                    sha = hashlib.sha256(data).hexdigest()
                    if sha != f["sha256"]:  # FS-1.2: edited outside the app after it was stored; exported as it is
                        changed.append(f["name"])
                        f["sha256"] = sha
                    z.writestr(f"files/{f['id']}{Path(f['path']).suffix}", data)
                rows = [{k: v for k, v in f.items() if k != "path"} for f in rows]  # where it sat is local
            z.writestr(f"{table}.json", json.dumps(rows, ensure_ascii=False, indent=1))
            counts[table] = len(rows)
        z.writestr("manifest.json", json.dumps({"format": FORMAT, "customer_id": customer_id, "exported_at": db.now(),
                                                "pack": pack.id, "pack_version": pack.version, "counts": counts,
                                                "changed_since_stored": changed},
                                               indent=1))
    return buf.getvalue()


def manifest(blob: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return json.loads(z.read("manifest.json"))


def _check(z: zipfile.ZipFile, customer_id: str) -> tuple[dict, dict[str, list[dict]]]:
    """Everything is checked before anything is written: format, pack, collections, file checksums, empty target."""
    try:
        manifest = json.loads(z.read("manifest.json"))
        names = set(z.namelist())
        data = {t: json.loads(z.read(f"{t}.json")) if f"{t}.json" in names or t != "lessons" else []
                for t in TABLES}  # an export from before lessons has none
    except (KeyError, ValueError) as e:
        raise ImportRefused(f"not a knowledge export: {e}")
    if manifest.get("format") != FORMAT:
        raise ImportRefused(f"export format {manifest.get('format')} isn't supported (this install reads {FORMAT})")
    pack = industry_pack()
    if manifest["pack"] != pack.id:
        raise ImportRefused(f"the export is for the {manifest['pack']} pack; this install uses {pack.id}")
    if manifest["pack_version"] > pack.version:
        raise ImportRefused(f"the export uses pack v{manifest['pack_version']}, newer than this install's "
                           f"v{pack.version}: update this install first")
    unknown = {r["collection"] for r in data["business_records"]} - set(pack.collections)
    if unknown:
        raise ImportRefused(f"collections this install's pack doesn't have: {', '.join(sorted(unknown))}")
    for f in data["files"]:
        blob = next((n for n in z.namelist() if n.startswith(f"files/{f['id']}.")), None)
        if blob is None or hashlib.sha256(z.read(blob)).hexdigest() != f["sha256"]:
            raise ImportRefused(f"file '{f['name']}' is missing or damaged in the export")
    if any(_rows(t, customer_id) for t in TABLES):
        raise ImportRefused("this install already has knowledge or files: import goes into an empty install "
                           "(it restores or moves, it doesn't merge)")
    return manifest, data


def import_zip(blob: bytes, customer_id: str) -> dict:
    """BK-8.2: all or nothing. Rows keep their ids, versions and history; the customer becomes this install's."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        manifest, data = _check(z, customer_id)
        written = []
        try:
            for f in data["files"]:
                name = next(n for n in z.namelist() if n.startswith(f"files/{f['id']}."))
                path = files._dir(customer_id) / Path(name).name
                path.write_bytes(z.read(name))
                written.append(path)
                f["path"] = str(path)
            with db.conn() as c:  # one transaction
                for table, rows in data.items():
                    for r in rows:
                        if "customer_id" in r:
                            r["customer_id"] = customer_id
                        cols = list(r)
                        c.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                  [db._encode(r[k]) for k in cols])
        except Exception:
            for p in written:
                p.unlink(missing_ok=True)
            raise
    unknown_users = sorted({r["user_id"] for r in data["knowledge"]} - set(users()))
    return {"counts": {t: len(rows) for t, rows in data.items()}, "from_customer": manifest["customer_id"],
            "pack_version": manifest["pack_version"], "unknown_users": unknown_users}
