"""Read one tax document (PDF, photo, text, e-mail) and extract cited facts with Claude."""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from steuerkit.ingest.cache import Cache
from steuerkit.ingest.catalog import CATEGORY_KEYS, catalog_text, default_category, default_label, default_unit
from steuerkit.ingest.identity import doc_fact_base, with_occurrences
from steuerkit.numbers import is_currency, norm_currency
from steuerkit.ledger import Fact, Source
from steuerkit.numbers import parse_date, parse_number

PDF_EXT = {".pdf"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
TEXT_EXT = {".txt", ".md"}
EMAIL_EXT = {".eml"}
DOC_EXT = PDF_EXT | IMAGE_EXT | TEXT_EXT | EMAIL_EXT

MAX_PDF_PAGES = 90
PDF_CHUNK_PAGES = 40
MAX_PDF_BYTES = 30 * 1024 * 1024
IMAGE_LONG_EDGE = 1568
PROMPT_VERSION = "doc-v1"

FACT_ITEM: dict[str, Any] = {
    "type": "object",
    "properties": {
        "field": {"type": "string", "description": "Catalog key, or 'other'"},
        "category": {"type": "string", "enum": CATEGORY_KEYS},
        "label": {"type": "string", "description": "Short label, e.g. 'Bruttoarbeitslohn' or 'Dell U2723QE Monitor'"},
        "value": {"type": ["number", "string", "boolean", "null"]},
        "unit": {"type": "string", "description": "ISO currency code of the printed amount (EUR, INR, USD ...), or km, days, date, text, bool"},
        "date": {"type": "string", "description": "ISO date of invoice/payment if printed, else ''"},
        "period": {"type": "string", "description": "Covered period if printed, e.g. 2025-10-01..2025-12-31"},
        "page": {"type": "integer", "description": "1-based page within the material you were given"},
        "locator": {"type": "string", "description": "Printed line/position label, e.g. 'Zeile 3', 'Pos. 2'"},
        "quote": {"type": "string", "description": "Verbatim snippet (max 120 chars) that shows the value"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "notes": {"type": "string"},
    },
    "required": ["field", "category", "label", "value", "unit", "page", "quote", "confidence"],
}

EXTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "doc_type": {
            "type": "string",
            "description": "Lohnsteuerbescheinigung, Rechnung, Quittung, Nebenkostenabrechnung, "
            "Spendenbescheinigung, Jahressteuerbescheinigung, Versicherungsnachweis, "
            "Leistungsbescheid, Arbeitsvertrag, other",
        },
        "issuer": {"type": "string"},
        "tax_year": {"type": ["integer", "null"]},
        "relevant": {"type": "boolean", "description": "false if nothing here matters for the tax return"},
        "facts": {"type": "array", "items": FACT_ITEM},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["doc_type", "relevant", "facts", "open_questions"],
}

SYSTEM_TEMPLATE = """You read one document for a German income tax return (Einkommensteuererklärung) for tax year {year}. The return will be prepared in the Taxfix app.

Rules:
- Record only what is printed in the document. Do not infer, estimate or compute values that are not printed. If a tax-relevant total is not printed, record the line items separately instead of summing them.
- Every fact needs page, a verbatim quote (copied exactly, max 120 characters) and a confidence.
- Use catalog field keys where they fit; otherwise use field "other" with a clear label.
- Amounts are numbers with a dot decimal (1234.56), as paid including VAT unless only net is shown. Set unit to the ISO code of the currency printed in the document (EUR for euro amounts, INR for rupees, USD ...). Never convert and never label a foreign amount EUR. Dates are ISO YYYY-MM-DD.
- Lohnsteuerbescheinigung: record every printed line that has a value, with locator "Zeile N", plus employer_name and employment_period. One document = one employer.
- Nebenkostenabrechnung: record only the §35a amounts (haushaltsnahe Dienstleistungen / Handwerkerleistungen) if they are shown, and the tenant's share if stated.
- Invoices for items with possible private use (laptop, phone, internet): record the amount and add an open question about the professional-use share.
- Documents for another tax year: still record the facts, with the correct tax_year.
- Study documents (tuition invoices, Semesterbeitrag, enrolment certificates, loan statements) belong to study_costs when the person was in a second degree; record the payment date, not only the invoice date.
- open_questions: what the return needs that this document implies but doesn't state. Short and concrete.

About this person in {year}: {context}

Catalog:
{catalog}"""


@dataclass
class Extraction:
    doc_type: str
    issuer: str
    relevant: bool
    facts: list[Fact] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)


def _b64(b: bytes) -> str:
    return base64.standard_b64encode(b).decode("ascii")


def _pdf_block(data: bytes) -> dict:
    return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": _b64(data)}}


def pdf_chunks(path: Path) -> list[tuple[list[dict], int]]:
    from pypdf import PdfReader, PdfWriter

    data = path.read_bytes()
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        # Owner-password-only PDFs (e.g. DATEV payslips) open with an empty user password; the model
        # can't read encrypted bytes, so send a decrypted copy. User-password PDFs raise here.
        if not reader.decrypt(""):
            raise ValueError(f"{path.name} is password-protected")
        writer = PdfWriter(clone_from=reader)
        buf = io.BytesIO()
        writer.write(buf)
        data = buf.getvalue()
        reader = PdfReader(io.BytesIO(data))
    n = len(reader.pages)
    if n <= MAX_PDF_PAGES and len(data) <= MAX_PDF_BYTES:
        return [([_pdf_block(data)], 0)]
    chunks: list[tuple[list[dict], int]] = []
    for start in range(0, n, PDF_CHUNK_PAGES):
        writer = PdfWriter()
        for i in range(start, min(n, start + PDF_CHUNK_PAGES)):
            writer.add_page(reader.pages[i])
        buf = io.BytesIO()
        writer.write(buf)
        chunks.append(([_pdf_block(buf.getvalue())], start))
    return chunks


def heic_to_jpeg(path: Path, run: Any = None, which: Any = None) -> bytes:
    """HEIC/HEIF photo -> JPEG bytes with the operating system's converter (macOS `sips`).

    Pillow cannot read HEIC, and the usual plugin's binary wheels are GPL-licensed, so this project does not
    depend on it. Elsewhere, convert the photo to JPEG yourself first.
    """
    import shutil
    import subprocess
    import tempfile

    sips = (which or shutil.which)("sips")
    if not sips:
        raise RuntimeError(f"{path.name}: HEIC photo; convert it to JPEG first (on macOS this happens "
                           "automatically with the built-in `sips`)")
    with tempfile.TemporaryDirectory(prefix="heic-") as tmp:
        out = Path(tmp) / "photo.jpg"
        p = (run or subprocess.run)([sips, "-s", "format", "jpeg", str(path), "--out", str(out)],
                                    capture_output=True, text=True, timeout=120)
        if p.returncode != 0 or not out.exists():
            raise RuntimeError(f"{path.name}: could not convert HEIC to JPEG ({(p.stderr or p.stdout or '').strip()[:200]})")
        return out.read_bytes()


def image_block(path: Path, long_edge: int = IMAGE_LONG_EDGE) -> dict:
    from PIL import Image, ImageOps

    src: Path | io.BytesIO = path
    if path.suffix.lower() in {".heic", ".heif"}:
        src = io.BytesIO(heic_to_jpeg(path))
    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((long_edge, long_edge))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64(buf.getvalue())}}


def _html_to_text(html: str) -> str:
    import html as html_mod
    import re

    html = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h[1-6]|table)>", "\n", html)
    html = re.sub(r"(?i)</t[dh]>", " | ", html)
    text = html_mod.unescape(re.sub(r"<[^>]+>", " ", html))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def email_text(raw: bytes) -> str:
    """Headers plus the readable body of an .eml (plain text preferred, else HTML stripped to text).

    Attachments are only listed by name: the e-mail export keeps them as separate files."""
    from email import policy
    from email.parser import BytesParser

    msg = BytesParser(policy=policy.default).parsebytes(raw)
    head = [f"{h}: {msg[h]}" for h in ("From", "To", "Date", "Subject") if msg[h]]
    plain, html, attachments = [], [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        if part.get_content_disposition() == "attachment" or part.get_filename():
            attachments.append(part.get_filename() or part.get_content_type())
            continue
        try:
            body = part.get_content()
        except Exception:
            body = (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
        if not isinstance(body, str):
            continue
        if part.get_content_type() == "text/plain":
            plain.append(body)
        elif part.get_content_type() == "text/html":
            html.append(body)
    body = "\n\n".join(plain).strip() or _html_to_text("\n".join(html))
    if attachments:
        head.append("Attachments: " + ", ".join(attachments))
    return "E-mail\n" + "\n".join(head) + "\n\n" + body


def content_chunks(path: Path) -> list[tuple[list[dict], int]]:
    ext = path.suffix.lower()
    if ext in PDF_EXT:
        return pdf_chunks(path)
    if ext in IMAGE_EXT:
        return [([image_block(path)], 0)]
    if ext in TEXT_EXT:
        return [([{"type": "text", "text": path.read_text(encoding="utf-8", errors="replace")[:100_000]}], 0)]
    if ext in EMAIL_EXT:
        return [([{"type": "text", "text": email_text(path.read_bytes())[:100_000]}], 0)]
    raise ValueError(f"Unsupported document type: {path.name}")


def _to_fact(raw: dict, *, rel: str, page_offset: int, doc_year: int | None, doc_type: str, issuer: str) -> Fact:
    fld = (raw.get("field") or "other").strip()
    unit = raw.get("unit") or default_unit(fld) or "text"
    if (len(unit) == 3 and unit.isalpha()) or unit in ("€", "₹", "$", "£"):
        unit = norm_currency(unit, unit) or unit  # 'eur' -> 'EUR', '₹' -> 'INR'
    value = raw.get("value")
    if (is_currency(unit) or unit in ("km", "days")) and isinstance(value, str):
        num = parse_number(value)
        value = num if num is not None else value
    d = parse_date(raw.get("date")) if raw.get("date") else None
    page = raw.get("page")
    foreign = f"amount is in {unit}, not EUR: conversion to EUR needed" if is_currency(unit) and unit != "EUR" else ""
    notes = "; ".join(x for x in [doc_type, issuer, raw.get("notes") or "", foreign] if x)
    return Fact(
        category=raw.get("category") or default_category(fld),
        field=fld,
        label=raw.get("label") or default_label(fld),
        value=value,
        unit=unit,
        date=d.isoformat() if d else None,
        period=raw.get("period") or None,
        tax_year=doc_year,
        sources=[
            Source(
                file=rel,
                page=(int(page) + page_offset) if isinstance(page, (int, float)) else None,
                locator=raw.get("locator") or None,
                quote=(raw.get("quote") or "")[:200] or None,
            )
        ],
        origin="document",
        confidence=float(raw.get("confidence") or 0.0),
        status="proposed",
        notes=notes or None,
    )


def extract_document(path: Path, llm: Any, *, tax_year: int, cache: Cache, rel: str,
                     context: str = "") -> Extraction:
    data = path.read_bytes()
    key = Cache.key(data, PROMPT_VERSION, llm.cfg.extract_model, str(tax_year), context)
    raw_chunks = cache.get(key)
    if raw_chunks is None:
        system = SYSTEM_TEMPLATE.format(year=tax_year, catalog=catalog_text(),
                                        context=context or "no profile yet")
        raw_chunks = []
        for blocks, offset in content_chunks(path):
            content = blocks + [{"type": "text", "text": f"File name: {path.name}. Extract the facts."}]
            out = llm.structured(
                system=system,
                content=content,
                tool_name="record_document_facts",
                description="Record the tax-relevant facts printed in this document, each with page and quote.",
                schema=EXTRACT_SCHEMA,
            )
            raw_chunks.append({"offset": offset, "out": out})
        cache.put(key, raw_chunks)

    result = Extraction(doc_type="", issuer="", relevant=False)
    for chunk in raw_chunks:
        out, offset = chunk["out"], chunk["offset"]
        result.doc_type = result.doc_type or out.get("doc_type", "")
        result.issuer = result.issuer or out.get("issuer", "")
        result.relevant = result.relevant or bool(out.get("relevant", True))
        doc_year = out.get("tax_year")
        for raw in out.get("facts", []):
            result.facts.append(
                _to_fact(raw, rel=rel, page_offset=offset, doc_year=doc_year,
                         doc_type=result.doc_type, issuer=result.issuer)
            )
        result.questions.extend(q for q in out.get("open_questions", []) if q)
    file_hash = Cache.key(data)
    prints = with_occurrences(doc_fact_base(file_hash, f.field, f.label, f.value, f.date) for f in result.facts)
    for f, fp in zip(result.facts, prints, strict=True):  # same id after a re-extraction that finds the same fact again
        f.fingerprint = fp
    return result
