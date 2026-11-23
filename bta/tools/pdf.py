"""PDF operations (doc 10), a local service: list, add and fill form fields, and extract text, with pypdf (BSD).

Operations never change their input: add_fields and fill_fields write a new file to the file store (PDF-1.1).
PDF content is untrusted data (PDF-1.4); sensitive fields' values are never returned or logged (PDF-1.5).
"""

import io
import json
import re

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, BooleanObject, DictionaryObject, FloatObject, NameObject, NumberObject,
                           StreamObject, TextStringObject)

from bta.tools import files
from bta.config import Agent
from bta.safety.sensitive import SENSITIVE_FIELD_HINT

_TYPES = {"/Tx": "text", "/Btn": "checkbox", "/Ch": "choice", "/Sig": "signature"}
_EDITABLE = ("text", "checkbox", "signature")
# PDF-1.9: a signing box's name says whose it is and what kind, e.g. "Client 1 signature", "Contractor initials 2"
_SIGNING = re.compile(r"^(?P<role>.+?) (?P<kind>signature|initials|date signed)(?: \d+)?$")
_TRUE = {"yes", "true", "on", "x", "checked", "1"}


class PdfError(Exception):
    pass


def _tool_error(e: Exception):
    from bta.tools.executor import ToolError
    return ToolError(str(e))


def run(agent: Agent, operation: str, args: dict, run_id: str | None) -> dict:
    try:
        f = files.resolve(agent.customer_id, args["file"])  # FS-1.3
        reader = PdfReader(io.BytesIO(files.read(f)))
        if reader.is_encrypted:
            raise PdfError("encrypted PDFs aren't supported (PDF-1.6)")
        if operation == "list_fields":
            return {"file": f["name"], "fields": list_fields(reader)}
        if operation == "extract_text":
            return {"file": f["name"], "pages": extract_text(reader, args["pages"])}
        if operation == "add_fields":
            data = add_fields(reader, _json_arg(args["fields"], list))
            return _saved(agent, f, data, "with fields", run_id, list_fields(PdfReader(io.BytesIO(data))))
        if operation == "copy_fields":  # PDF-1.8: a template's fields onto another copy of the same document
            template = PdfReader(io.BytesIO(files.read(files.resolve(agent.customer_id, args["fields_from"]))))
            data = add_fields(reader, template_fields(template, len(reader.pages)))
            return _saved(agent, f, data, "with fields", run_id, list_fields(PdfReader(io.BytesIO(data))))
        if operation == "fill_fields":
            values = {k: str(v) for k, v in _json_arg(args["values"], dict).items() if str(v).strip()}
            leave = [str(n) for n in _json_arg(args.get("leave_blank") or "[]", list)]
            fields = list_fields(reader)
            signing = [n for n in values if any(x["name"] == n and x["type"] == "signature" for x in fields)]
            if signing:  # PDF-1.9: signed by the signer, never filled
                raise PdfError(f"{', '.join(repr(n) for n in signing)} is a signing box; signers fill it in DocuSign")
            check_coverage([x["name"] for x in fields if x["type"] != "signature"], values, leave)
            data = fill_fields(reader, values)
            return {**_saved(agent, f, data, "filled", run_id, list_fields(PdfReader(io.BytesIO(data)))),
                    "left_blank": leave}
    except (PdfError, files.FileError) as e:
        raise _tool_error(e)
    raise _tool_error(PdfError(f"'{operation}' is not an operation of PDF"))


def _json_arg(raw, type_):
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError as e:
        raise PdfError(f"not valid JSON: {e.msg}")
    if not isinstance(value, type_):
        raise PdfError(f"expected a JSON {'list' if type_ is list else 'object'}")
    return value


def _saved(agent: Agent, f: dict, data: bytes, what: str, run_id: str | None, fields: list[dict]) -> dict:
    """PDF-1.1: a new file, named after the input and the run."""
    stem = f["name"][:-4] if f["name"].lower().endswith(".pdf") else f["name"]
    out = files.save_output(agent.customer_id, f"{stem} ({what}{', run ' + run_id if run_id else ''}).pdf", data,
                            run_id, None)
    return {"file": out["name"], "from": f["name"], "fields": fields}


def _sensitive(name: str) -> bool:
    return bool(SENSITIVE_FIELD_HINT.search(name or ""))


def _widgets(reader: PdfReader) -> dict[str, tuple[int, list[float]]]:
    """Each field's page (from 1) and position, from the pages' widget annotations."""
    out = {}
    for p, page in enumerate(reader.pages, start=1):
        for a in page.get("/Annots") or []:
            a = a.get_object()
            if a.get("/Subtype") != "/Widget":
                continue
            name = a.get("/T") or (a.get("/Parent") or {}).get("/T")
            if name is not None and str(name) not in out:
                out[str(name)] = (p, [round(float(x), 1) for x in a.get("/Rect", [])])
    return out


def list_fields(reader: PdfReader) -> list[dict]:
    where = _widgets(reader)
    out = []
    for name, fld in (reader.get_fields() or {}).items():
        ftype = _TYPES.get(fld.get("/FT"), "other")
        value = fld.get("/V")
        value = "" if value is None else str(value)
        if ftype == "checkbox":
            value = "yes" if value not in ("", "/Off") else "no"
        item = {"name": name, "type": ftype, "value": "[sensitive]" if _sensitive(name) and value else value}
        if fld.get("/Opt"):
            item["options"] = [str(o[1] if isinstance(o, list) else o) for o in fld["/Opt"]]
        if ftype == "signature" and (box := signing_box(name)):
            item["signer"], item["kind"] = box
        if name in where:
            item["page"], item["position"] = where[name]
        out.append(item)
    return out


def signing_box(name: str) -> tuple[str, str] | None:
    """PDF-1.9: (signer role, kind) for a signing box's name, or None if the name isn't one."""
    m = _SIGNING.match(name.strip())
    return (m.group("role"), m.group("kind")) if m else None


def extract_text(reader: PdfReader, pages: str) -> list[dict]:
    """Text per page, for code to read values from. `pages` is "all" or numbers like "1-2,4"."""
    count = len(reader.pages)
    wanted: list[int] = []
    if pages.strip().lower() in ("", "all"):
        wanted = list(range(1, count + 1))
    else:
        for part in pages.split(","):
            a, _, b = part.strip().partition("-")
            if not a.isdigit() or (b and not b.isdigit()):
                raise PdfError(f"'{pages}' isn't a page list like 1-2,4")
            wanted += list(range(int(a), int(b or a) + 1))
    if any(not 1 <= p <= count for p in wanted):
        raise PdfError(f"the file has {count} page(s)")
    return [{"page": p, "text": reader.pages[p - 1].extract_text() or ""} for p in wanted]


def template_fields(template: PdfReader, pages: int) -> list[dict]:
    """PDF-1.8: the template's fields as add_fields specs. Its pages must match the target's."""
    if len(template.pages) != pages:
        raise PdfError(f"the template has {len(template.pages)} page(s) and the file has {pages}; they must be the "
                       "same document")
    specs = []
    for fld in list_fields(template):
        if fld["type"] not in _EDITABLE or "position" not in fld:
            raise PdfError(f"the template's field '{fld['name']}' can't be copied (only text and checkbox fields and "
                           "signing boxes)")
        specs.append({"name": fld["name"], "type": fld["type"], "page": fld["page"], "position": fld["position"]})
    if not specs:
        raise PdfError("the template has no fields")
    return specs


def _ensure_acroform(writer: PdfWriter) -> DictionaryObject:
    root = writer._root_object
    if "/AcroForm" not in root:
        root[NameObject("/AcroForm")] = writer._add_object(DictionaryObject({NameObject("/Fields"): ArrayObject()}))
    form = root["/AcroForm"].get_object()
    form.setdefault(NameObject("/Fields"), ArrayObject())
    fonts = DictionaryObject({
        NameObject("/Helv"): writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})),
        NameObject("/ZaDb"): writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/ZapfDingbats")})),
    })
    dr = form.setdefault(NameObject("/DR"), DictionaryObject())
    dr = dr.get_object()
    existing = dr.setdefault(NameObject("/Font"), DictionaryObject()).get_object()
    for k, v in fonts.items():
        existing.setdefault(k, v)
    form.setdefault(NameObject("/DA"), TextStringObject("/Helv 0 Tf 0 g"))
    form[NameObject("/NeedAppearances")] = BooleanObject(True)
    return form


def _checkbox_appearances(writer: PdfWriter, w: float, h: float, font) -> DictionaryObject:
    """A check mark (ZapfDingbats "4") when on, nothing when off."""
    def stream(content: bytes):
        s = StreamObject()
        s.set_data(content)
        s.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                  NameObject("/BBox"): ArrayObject([FloatObject(0), FloatObject(0), FloatObject(w), FloatObject(h)]),
                  NameObject("/Resources"): DictionaryObject({NameObject("/Font"): DictionaryObject(
                      {NameObject("/ZaDb"): font})})})
        return writer._add_object(s)
    size = max(min(w, h) - 2, 4)
    on = stream(f"q BT /ZaDb {size:.1f} Tf 0 g 1 {max((h - size) / 2 + 1, 1):.1f} Td (4) Tj ET Q".encode())
    return DictionaryObject({NameObject("/N"): DictionaryObject({NameObject("/Yes"): on,
                                                                 NameObject("/Off"): stream(b"")})})


def add_fields(reader: PdfReader, fields: list[dict]) -> bytes:
    """PDF-1.3: new names only, on an existing page, inside the page."""
    writer = PdfWriter(clone_from=reader)
    existing = set((reader.get_fields() or {}).keys())
    form = _ensure_acroform(writer)
    for spec in fields:
        name = str(spec.get("name", "")).strip()
        ftype = spec.get("type", "text")
        page_no = spec.get("page")
        rect = spec.get("position") or spec.get("rect")
        if not name or name in existing:
            raise PdfError(f"field name '{name}' is empty or already in the file")
        if ftype not in _EDITABLE:
            raise PdfError(f"field '{name}': type must be text, checkbox or signature")
        if ftype == "signature" and not signing_box(name):
            raise PdfError(f"signing box '{name}': name it \"<signer> signature\", \"<signer> initials\" or "
                           "\"<signer> date signed\"")
        if not isinstance(page_no, int) or not 1 <= page_no <= len(writer.pages):
            raise PdfError(f"field '{name}': page {page_no} isn't in the file")
        page = writer.pages[page_no - 1]
        box = [float(x) for x in page.mediabox]
        if not (isinstance(rect, list) and len(rect) == 4):
            raise PdfError(f"field '{name}': position must be [x1, y1, x2, y2]")
        x1, y1, x2, y2 = (float(v) for v in rect)
        if not (box[0] <= x1 < x2 <= box[2] and box[1] <= y1 < y2 <= box[3]):
            raise PdfError(f"field '{name}': position is outside the page")
        annot = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/T"): TextStringObject(name), NameObject("/F"): NumberObject(4),
            NameObject("/Rect"): ArrayObject([FloatObject(v) for v in (x1, y1, x2, y2)]),
            NameObject("/P"): page.indirect_reference,
        })
        if spec.get("label"):
            annot[NameObject("/TU")] = TextStringObject(str(spec["label"]))
        if ftype == "text":
            annot.update({NameObject("/FT"): NameObject("/Tx"), NameObject("/V"): TextStringObject(""),
                          NameObject("/DA"): TextStringObject("/Helv 10 Tf 0 g")})
        elif ftype == "signature":
            annot[NameObject("/FT")] = NameObject("/Sig")
        else:
            annot.update({NameObject("/FT"): NameObject("/Btn"), NameObject("/V"): NameObject("/Off"),
                          NameObject("/AS"): NameObject("/Off"), NameObject("/DA"): TextStringObject("/ZaDb 0 Tf 0 g"),
                          NameObject("/AP"): _checkbox_appearances(writer, x2 - x1, y2 - y1,
                                                                   form["/DR"].get_object()["/Font"]["/ZaDb"])})
        ref = writer._add_object(annot)
        if "/Annots" not in page:
            page[NameObject("/Annots")] = ArrayObject()
        page["/Annots"].get_object().append(ref)
        form["/Fields"].get_object().append(ref)
        existing.add(name)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def replace_fields(reader: PdfReader, fields: list[dict]) -> bytes:
    """PDF-1.7: the field editor's save. Every form field is removed, then `fields` are added (PDF-1.3 checks).
    Only text and checkbox fields and signing boxes can be edited, so a file with other kinds is refused rather than
    losing them."""
    other = [f["name"] for f in list_fields(reader) if f["type"] not in _EDITABLE]
    if other:
        raise PdfError(f"the file has fields the editor can't keep: {', '.join(other)}")
    writer = PdfWriter(clone_from=reader)
    for page in writer.pages:
        if "/Annots" in page:
            kept = ArrayObject([a for a in page["/Annots"].get_object() if a.get_object().get("/Subtype") != "/Widget"])
            page[NameObject("/Annots")] = kept
    if "/AcroForm" in writer._root_object:
        writer._root_object["/AcroForm"].get_object()[NameObject("/Fields")] = ArrayObject()
    out = io.BytesIO()
    writer.write(out)
    return add_fields(PdfReader(io.BytesIO(out.getvalue())), fields)


def check_coverage(fields: list[str], values: dict[str, str], leave_blank: list[str]) -> None:
    """PDF-1.2a: every field gets a value or is named as left for a person (an ID number, a signature). A fill never
    leaves a field empty silently."""
    unknown = [n for n in values if n not in fields]
    if unknown:  # PDF-1.2: reported first, as the more specific mistake
        raise PdfError(f"no field named {', '.join(repr(k) for k in unknown)} in the file")
    unknown = [n for n in leave_blank if n not in fields]
    if unknown:
        raise PdfError(f"leave_blank names no field {', '.join(repr(n) for n in unknown)} in the file")
    missing = [n for n in fields if n not in values and n not in leave_blank]
    if missing:
        raise PdfError(f"no value for field(s) {', '.join(repr(n) for n in missing)}; give each a value or list it in "
                       "leave_blank")


def fill_fields(reader: PdfReader, values: dict[str, str]) -> bytes:
    """PDF-1.2: only existing fields; a choice value must be one of its options; values are read back."""
    current = {f["name"]: f for f in list_fields(reader)}
    unknown = [k for k in values if k not in current]
    if unknown:
        raise PdfError(f"no field named {', '.join(repr(k) for k in unknown)} in the file")
    for k, v in values.items():
        opts = current[k].get("options")
        if current[k]["type"] == "choice" and opts and v not in opts:
            raise PdfError(f"'{v}' isn't one of the options for '{k}'")
    writer = PdfWriter(clone_from=reader)
    _ensure_acroform(writer)
    text_values = {k: v for k, v in values.items() if current[k]["type"] != "checkbox"}
    for page in writer.pages:
        names = set()
        for a in page.get("/Annots") or []:
            a = a.get_object()
            t = a.get("/T") or (a.get("/Parent") or {}).get("/T")
            if t is None or str(t) not in values:
                continue
            names.add(str(t))
            if current[str(t)]["type"] == "checkbox":
                state = NameObject(_on_state(a) if values[str(t)].strip().lower() in _TRUE else "/Off")
                target = a.get("/Parent").get_object() if "/Parent" in a and "/T" not in a else a
                target[NameObject("/V")] = state
                a[NameObject("/AS")] = state
        mine = {k: v for k, v in text_values.items() if k in names}
        if mine:
            writer.update_page_form_field_values(page, mine, auto_regenerate=False)
    out = io.BytesIO()
    writer.write(out)
    data = out.getvalue()
    back = {f["name"]: f for f in list_fields(PdfReader(io.BytesIO(data)))}  # read back (as TE-4.5)
    for k, v in values.items():
        want = ("yes" if v.strip().lower() in _TRUE else "no") if current[k]["type"] == "checkbox" else v
        got = back.get(k, {}).get("value")
        if got != want and not (got == "[sensitive]" and _sensitive(k)):
            raise PdfError(f"read-back of field '{k}' doesn't match what was filled")
    return data


def _on_state(annot) -> str:
    states = [str(k) for k in ((annot.get("/AP") or {}).get("/N") or {}).keys() if str(k) != "/Off"]
    return states[0] if states else "/Yes"


def for_signing(reader: PdfReader) -> tuple[bytes, list[dict]]:
    """DS-1.3: the document as signers see it, with filled values flattened into the page and no form fields left,
    and its signing boxes: signer, kind, page, and position in points from the page's top left."""
    fields = list_fields(reader)
    boxes = []
    for f in fields:
        if f["type"] == "signature" and "signer" in f and "position" in f:
            x1, y1, x2, y2 = f["position"]
            top = float(reader.pages[f["page"] - 1].mediabox[3])
            boxes.append({"signer": f["signer"], "kind": f["kind"], "page": f["page"],
                          "x": round(x1), "y": round(top - y2), "width": round(x2 - x1), "height": round(y2 - y1)})
    values = {f["name"]: f["value"] for f in fields if f["type"] in ("text", "choice") and f["value"]}
    checked = {f["name"] for f in fields if f["type"] == "checkbox" and f["value"] == "yes"}
    writer = PdfWriter(clone_from=reader)
    for page in writer.pages:
        names = {str(a.get_object().get("/T")) for a in page.get("/Annots") or []}
        mine = {k: v for k, v in values.items() if k in names}
        mine.update({k: "/" + _on_state_name(page, k) for k in checked if k in names})
        if mine:
            writer.update_page_form_field_values(page, mine, auto_regenerate=False, flatten=True)
    writer.remove_annotations(subtypes="/Widget")
    if "/AcroForm" in writer._root_object:
        del writer._root_object["/AcroForm"]
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), boxes


def _on_state_name(page, name: str) -> str:
    for a in page.get("/Annots") or []:
        a = a.get_object()
        if str(a.get("/T")) == name:
            return _on_state(a).lstrip("/")
    return "Yes"


def masked(values: dict[str, str]) -> dict[str, str]:
    """PDF-1.5: values of sensitive fields, as they may appear in logs."""
    return {k: ("[sensitive]" if _sensitive(k) else v) for k, v in values.items()}

