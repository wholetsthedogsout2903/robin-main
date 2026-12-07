"""The customer's file store (FS-1.x): files added as a setup step, and files runs produce. Files are never
overwritten or deleted by a run; each is stored under its own id."""

import hashlib
import shutil
from pathlib import Path

from bta import db
from bta.config import settings


class FileError(Exception):
    pass


def _dir(customer_id: str) -> Path:
    d = settings().data_path / "files" / customer_id
    d.mkdir(parents=True, exist_ok=True)
    return d


KINDS = (".pdf", ".csv", ".xlsx")  # FS-1.4


def _check(name: str, size: int) -> None:
    if not name.lower().endswith(KINDS):
        raise FileError("only PDF, CSV and XLSX files can be stored for now (FS-1.4)")
    if size > settings().max_file_mb * 1024 * 1024:
        raise FileError(f"files can be at most {settings().max_file_mb} MB (FS-1.4)")


def _unique(customer_id: str, name: str) -> str:
    """FS-1.2: a run's output never takes an existing file's name."""
    suffix = Path(name).suffix
    stem = name[:-len(suffix)] if suffix else name
    candidate, n = name, 2
    while find(customer_id, candidate):
        candidate, n = f"{stem} ({n}){suffix}", n + 1
    return candidate


def _save(customer_id: str, name: str, data: bytes, origin: dict, run_id: str | None, subtask: int | None) -> dict:
    _check(name, len(data))
    fid = db.new_id()
    path = _dir(customer_id) / f"{fid}{Path(name).suffix.lower()}"
    path.write_bytes(data)
    db.execute("INSERT INTO files (id, customer_id, name, sha256, path, size, origin, run_id, subtask_index, created_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", fid, customer_id, name, hashlib.sha256(data).hexdigest(),
               str(path), len(data), origin, run_id, subtask, db.now())
    return get(fid)


def add(customer_id: str, source: str, name: str | None, added_by: str) -> dict:
    """FS-1.1: a setup step (admin CLI), never through a prompt. A name already in the store is refused."""
    src = Path(source)
    if not src.is_file():
        raise FileError(f"no file at {source}")
    return add_bytes(customer_id, (name or src.name), src.read_bytes(), added_by)


def add_bytes(customer_id: str, name: str, data: bytes, added_by: str) -> dict:
    """FS-1.1: a file the manager adds, from the CLI or uploaded on the Files screen."""
    name = Path(name.strip()).name
    if find(customer_id, name):
        raise FileError(f"the store already has a file named '{name}'; add it under another name")
    return _save(customer_id, name, data, {"kind": "added", "by": added_by}, None, None)


def add_edited(customer_id: str, name: str, data: bytes, source: dict, by: str) -> dict:
    """PDF-1.7: a copy a person made in the field editor. A new name makes a new file, and its source is never
    changed. Saving a template made in the editor under its own name updates it in place: a setup step, not a run
    (FS-1.2). The previous version's bytes stay on disk."""
    name = name.strip()
    found = find(customer_id, name)
    if found and not (found[0]["id"] == source["id"] and (source["origin"] or {}).get("kind") == "fields placed"):
        raise FileError(f"the store already has a file named '{name}'; save it under another name")
    if found:
        _check(name, len(data))
        path = _dir(customer_id) / f"{db.new_id()}{Path(name).suffix.lower()}"
        path.write_bytes(data)
        db.execute("UPDATE files SET sha256 = ?, path = ?, size = ?, origin = ?, created_at = ? WHERE id = ?",
                   hashlib.sha256(data).hexdigest(), str(path), len(data),
                   {**source["origin"], "by": by, "previous": source["path"]}, db.now(), source["id"])
        return get(source["id"])
    return _save(customer_id, name, data, {"kind": "fields placed", "by": by, "from": source["name"]}, None, None)


def save_output(customer_id: str, name: str, data: bytes, run_id: str | None, subtask: int | None,
                origin: dict | None = None) -> dict:
    """FS-1.2: a file a run produced, recording the run and subtask."""
    return _save(customer_id, _unique(customer_id, name), data, origin or {"kind": "run output"}, run_id, subtask)


def get(file_id: str) -> dict | None:
    return db.one("SELECT * FROM files WHERE id = ?", file_id)


def find(customer_id: str, name: str) -> list[dict]:
    return db.query("SELECT * FROM files WHERE customer_id = ? AND lower(name) = lower(?)", customer_id, name.strip())


def resolve(customer_id: str, name: str) -> dict:
    """FS-1.3: a name must match exactly one file."""
    found = find(customer_id, name)
    if len(found) != 1:
        raise FileError(f"no file named '{name}' in the file store" if not found
                        else f"more than one file is named '{name}'")
    return found[0]


def read(f: dict) -> bytes:
    return Path(f["path"]).read_bytes()


def listing(customer_id: str) -> list[dict]:
    return db.query("SELECT * FROM files WHERE customer_id = ? ORDER BY created_at", customer_id)


def copy_out(f: dict, dest: str) -> None:
    shutil.copyfile(f["path"], dest)
