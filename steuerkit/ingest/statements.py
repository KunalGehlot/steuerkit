"""Bank statements -> transactions -> deduction candidates.

CSV/XLSX exports are parsed locally (German bank formats: ING, DKB, Sparkasse, N26, comdirect ...).
If the columns can't be recognised, the model maps them from the first lines only. PDF statements
are read by the model. Classification sends compact one-line transactions, never whole files.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from steuerkit.ingest.cache import Cache
from steuerkit.ingest.catalog import CATEGORY_KEYS, catalog_text, default_category, default_label
from steuerkit.ingest.documents import pdf_chunks
from steuerkit.ingest.identity import assign_txn_fingerprints
from steuerkit.ingest.parallel import parallel_map
from steuerkit.countries import bank_currency_rules
from steuerkit.ledger import Fact, Source
from steuerkit.numbers import norm_currency, parse_date, parse_number

STATEMENT_EXT = {".csv", ".txt", ".xlsx", ".xls", ".pdf"}
CLASSIFY_BATCH = 200
PROMPT_VERSION = "stmt-v2"  # v2: transactions carry a currency (keys the PDF transcription cache)
CLASSIFY_VERSION = "classify-v3"  # v3: answers are cached per transaction fingerprint, not per batch


@dataclass
class Txn:
    ref: str
    file: str
    row: int | None
    date: date | None
    amount: float
    counterparty: str
    purpose: str
    page: int | None = None
    currency: str = "EUR"  # ISO 4217 code of `amount`; EUR only when nothing says otherwise
    fp: str = ""  # stable fingerprint (see steuerkit.ingest.identity); set by load_statements

    def money(self) -> str:
        return f"{self.amount:.2f}" + ("" if self.currency == "EUR" else f" {self.currency}")

    def line(self) -> str:
        cp = " ".join(self.counterparty.split())[:60]
        pu = " ".join(self.purpose.split())[:140]
        return f"{self.ref}|{self.date.isoformat() if self.date else '?'}|{self.money()}|{cp}|{pu}"


# ---------------------------------------------------------------- column recognition
ROLE_KEYWORDS: dict[str, list[str]] = {
    "date": ["buchungstag", "buchungsdatum", "buchung", "datum", "date", "booking date", "transaction date", "txn date"],
    "valuta": ["valuta", "valutadatum", "wertstellung", "value date"],
    "amount": ["betrag", "betrag (eur)", "betrag (€)", "betrag in eur", "umsatz", "amount", "umsatz in eur"],
    "debit": ["soll", "belastung", "debit", "ausgang", "withdrawal"],
    "credit": ["haben", "gutschrift", "credit", "eingang", "deposit"],
    "counterparty": [
        "auftraggeber/empfänger", "empfänger", "auftraggeber", "zahlungsempfänger", "zahlungsempfänger*in",
        "zahlungspflichtige*r", "beguenstigter/zahlungspflichtiger", "begünstigter/zahlungspflichtiger",
        "name", "payee", "partner name", "counterparty", "empfänger/auftraggeber",
    ],
    "currency": ["währung", "waehrung", "currency", "ccy", "curr"],
    "purpose": ["verwendungszweck", "buchungstext", "beschreibung", "purpose", "reference", "vorgang",
                "umsatzart", "text", "details", "payment reference", "description", "narration", "particulars", "remarks"],
}
EXCLUDE = ("saldo", "fremd", "foreign", "kurs", "währung", "waehrung", "currency", "iban", "bic", "konto")


def _norm(cell: Any) -> str:
    return str(cell or "").strip().strip('"').strip().lower()


def _match_role(header: str, role: str) -> int:
    """2 = exact keyword, 1 = keyword contained, 0 = no match."""
    if any(x in header for x in EXCLUDE) and role in ("amount", "debit", "credit", "counterparty"):
        return 0
    if role == "amount" and any(x in header for x in ("withdrawal", "deposit", "debit", "credit")):
        return 0  # "Withdrawal Amount (INR)" is a debit column, not the signed amount
    if len(header) > 40:  # metadata lines, not column names
        return 0
    best = 0
    for kw in ROLE_KEYWORDS[role]:
        if header == kw:
            return 2
        if len(kw) >= 5 and (header.startswith(kw) or f" {kw}" in header or f"/{kw}" in header):
            best = 1
    return best


def map_header(cells: list[str]) -> dict[str, list[int]] | None:
    heads = [_norm(c) for c in cells]
    roles: dict[str, list[int]] = {}
    used: set[int] = set()
    for role in ("valuta", "date", "amount", "debit", "credit"):
        scored = [(_match_role(h, role), i) for i, h in enumerate(heads) if i not in used]
        scored = [s for s in scored if s[0] > 0]
        if scored:
            scored.sort(key=lambda s: (-s[0], s[1]))
            roles[role] = [scored[0][1]]
            used.add(scored[0][1])
    cur = [i for i, h in enumerate(heads) if i not in used and _match_role(h, "currency") > 0]
    if cur:  # ING has a Währung column after Saldo and another after Betrag: take the one after the amount
        anchor = max((roles[r][0] for r in ("amount", "credit", "debit") if r in roles), default=-1)
        roles["currency"] = [next((i for i in cur if i > anchor), cur[0])]
        used.add(roles["currency"][0])
    for role in ("counterparty", "purpose"):
        idx = [i for i, h in enumerate(heads) if i not in used and _match_role(h, role) > 0]
        if idx:
            roles[role] = idx
            used.update(idx)
    if "date" not in roles and "valuta" in roles:
        roles["date"] = roles.pop("valuta")
    if "date" in roles and ("amount" in roles or ("debit" in roles and "credit" in roles)):
        return roles
    return None


def _rows_from_csv_text(text: str) -> tuple[list[list[str]], str] | None:
    best: tuple[int, list[list[str]], str] | None = None
    for delim in (";", ",", "\t"):
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        width = max((len(r) for r in rows[:60]), default=0)
        if width >= 3 and (best is None or width > best[0]):
            best = (width, rows, delim)
    return (best[1], best[2]) if best else None


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


# Some banks abroad export statements without a currency column; the bank itself tells the currency.
# A file's bank is a property of the file, not the person, so every country preset applies here.
BANK_CURRENCY = bank_currency_rules()
_HEADER_CCY = re.compile(r"\(\s*([A-Za-z]{2,3}\.?|[€₹$£])\s*\)|\bin\s+([A-Za-z]{3})\b|([€₹$£])")
_META_CCY = re.compile(r"(?:currency|währung|waehrung)\W+([A-Za-z]{3})\b", re.IGNORECASE)


def detect_currency(rows: list[list[Any]], header_idx: int, roles: dict[str, list[int]], file: str) -> str | None:
    """The file's currency from its header, metadata lines or bank name; None when nothing indicates one."""
    meta = " ".join(str(c) for r in rows[:header_idx] for c in r if c not in (None, ""))
    if m := _META_CCY.search(meta):
        return norm_currency(m.group(1))
    header = rows[header_idx] if header_idx < len(rows) else []
    for role in ("amount", "debit", "credit"):
        for i in roles.get(role, []):
            if i < len(header):
                for m in _HEADER_CCY.finditer(str(header[i])):  # "in der" is not a currency; keep looking
                    if c := norm_currency(next(g for g in m.groups() if g)):
                        return c
    for rx, c in BANK_CURRENCY:
        if rx.search(f"{meta} {Path(file).name}"):
            return c
    return None


def rows_to_txns(rows: list[list[Any]], *, header_idx: int, roles: dict[str, list[int]],
                 file: str, file_idx: int, default_currency: str = "EUR") -> list[Txn]:
    out: list[Txn] = []
    di = roles["date"][0]
    for r_i in range(header_idx + 1, len(rows)):
        row = rows[r_i]
        if not row or all(_norm(c) == "" for c in row):
            continue

        def cell(i: int, row: list[Any] = row) -> Any:
            return row[i] if i < len(row) else ""

        d = parse_date(cell(di))
        if d is None:
            continue
        if "amount" in roles:
            amt = parse_number(cell(roles["amount"][0]))
        else:
            debit = parse_number(cell(roles["debit"][0])) or 0.0
            credit = parse_number(cell(roles["credit"][0])) or 0.0
            amt = credit - abs(debit)
        if amt is None:
            continue
        cp = " / ".join(str(cell(i)).strip() for i in roles.get("counterparty", []) if str(cell(i)).strip())
        pu = " / ".join(str(cell(i)).strip() for i in roles.get("purpose", []) if str(cell(i)).strip())
        cur = norm_currency(cell(roles["currency"][0]), default_currency) if "currency" in roles else default_currency
        out.append(Txn(ref=f"s{file_idx}:r{r_i + 1}", file=file, row=r_i + 1, date=d,
                       amount=amt, counterparty=cp, purpose=pu, currency=cur or default_currency))
    return out


def find_header(rows: list[list[Any]], scan: int = 40) -> tuple[int, dict[str, list[int]]] | None:
    """First row whose cells name the columns AND is followed by rows that parse as bookings."""
    for i, row in enumerate(rows[:scan]):
        roles = map_header([str(c) for c in row])
        if not roles:
            continue
        following = [r for r in rows[i + 1:i + 30] if r and any(_norm(c) for c in r)][:3]
        probe = [row] + following
        if rows_to_txns(probe, header_idx=0, roles=roles, file="", file_idx=0):
            return i, roles
    return None


MAP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "header_row_index": {"type": "integer", "description": "0-based index of the header row"},
        "date_col": {"type": "integer"},
        "amount_col": {"type": ["integer", "null"]},
        "debit_col": {"type": ["integer", "null"]},
        "credit_col": {"type": ["integer", "null"]},
        "counterparty_cols": {"type": "array", "items": {"type": "integer"}},
        "purpose_cols": {"type": "array", "items": {"type": "integer"}},
        "currency_col": {"type": ["integer", "null"], "description": "Column with a per-booking currency code"},
        "currency": {"type": ["string", "null"], "description": "ISO 4217 code of the account/statement, e.g. EUR or INR"},
    },
    "required": ["header_row_index", "date_col", "counterparty_cols", "purpose_cols"],
}


def _llm_map(rows: list[list[Any]], llm: Any) -> tuple[int, dict[str, list[int]], str | None] | None:
    preview = "\n".join(f"{i}: " + " | ".join(str(c) for c in r) for i, r in enumerate(rows[:25]))
    out = llm.structured(
        system="You map the columns of a bank statement export. Columns are 0-based.",
        content=[{"type": "text", "text": f"First rows (row index: cells):\n{preview}"}],
        tool_name="map_columns",
        description="Identify the header row, which columns hold date, amount, counterparty, purpose and "
        "currency, and the statement currency.",
        schema=MAP_SCHEMA,
    )
    roles: dict[str, list[int]] = {"date": [out["date_col"]]}
    if out.get("amount_col") is not None:
        roles["amount"] = [out["amount_col"]]
    elif out.get("debit_col") is not None and out.get("credit_col") is not None:
        roles["debit"], roles["credit"] = [out["debit_col"]], [out["credit_col"]]
    else:
        return None
    roles["counterparty"] = out.get("counterparty_cols") or []
    roles["purpose"] = out.get("purpose_cols") or []
    if out.get("currency_col") is not None:
        roles["currency"] = [out["currency_col"]]
    return out["header_row_index"], roles, norm_currency(out.get("currency"))


class _TableParser(HTMLParser):
    """Collects the cells of every <tr> of an HTML table export."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None:
            self.rows[-1].append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _rows_from_xls(path: Path) -> list[list[Any]] | None:
    """Legacy .xls: real BIFF via xlrd; otherwise an HTML table or delimited text with an .xls name
    (common for exports of some banks abroad)."""
    data = path.read_bytes()
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        import xlrd

        book = xlrd.open_workbook(file_contents=data)
        sheet = book.sheet_by_index(0)
        rows: list[list[Any]] = []
        for r in range(sheet.nrows):
            row: list[Any] = []
            for c in range(sheet.ncols):
                cell = sheet.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        row.append(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode))
                    except Exception:
                        row.append(cell.value)
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
                    row.append("")
                else:
                    row.append(cell.value)
            rows.append(row)
        return rows
    text = _decode(data)
    if re.search(r"<\s*(table|tr)\b", text, re.IGNORECASE):
        parser = _TableParser()
        parser.feed(text)
        return parser.rows or None
    parsed = _rows_from_csv_text(text)
    return parsed[0] if parsed else None


def load_tabular(path: Path, *, file: str, file_idx: int, llm: Any | None) -> list[Txn]:
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        rows = [[c if c is not None else "" for c in r] for r in wb.active.iter_rows(values_only=True)]
    elif path.suffix.lower() == ".xls":
        rows = _rows_from_xls(path) or []
        if not rows:
            return []
    else:
        parsed = _rows_from_csv_text(_decode(path.read_bytes()))
        if not parsed:
            return []
        rows = parsed[0]
    found = find_header(rows)
    stated: str | None = None
    if found is None and llm is not None:
        mapped = _llm_map(rows, llm)
        found = mapped[:2] if mapped else None
        stated = mapped[2] if mapped else None
    if found is None:
        raise ValueError(f"Could not recognise the columns in {path.name}")
    header_idx, roles = found
    default = detect_currency(rows, header_idx, roles, file) or stated or "EUR"
    return rows_to_txns(rows, header_idx=header_idx, roles=roles, file=file, file_idx=file_idx,
                        default_currency=default)


PDF_TXN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "currency": {"type": ["string", "null"],
                     "description": "ISO 4217 code of the statement/account currency as printed (EUR, INR, USD ...); "
                     "null only if the document shows none"},
        "transactions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "Booking date, ISO"},
                    "amount": {"type": "number", "description": "Negative for debits, in the printed currency; "
                               "never convert"},
                    "currency": {"type": ["string", "null"],
                                 "description": "ISO code if this booking shows its own currency, else null"},
                    "counterparty": {"type": "string"},
                    "purpose": {"type": "string"},
                    "page": {"type": "integer"},
                },
                "required": ["date", "amount", "counterparty", "purpose", "page"],
            },
        }
    },
    "required": ["transactions"],
}


def load_pdf_statement(path: Path, *, file: str, file_idx: int, llm: Any, cache: Cache) -> list[Txn]:
    data = path.read_bytes()
    key = Cache.key(data, PROMPT_VERSION, "pdf-txns", llm.cfg.extract_model)
    chunks = cache.get(key)
    if chunks is None:
        chunks = []
        for blocks, offset in pdf_chunks(path):
            out = llm.structured(
                system="You transcribe bank statement bookings exactly. One entry per booking line; "
                "skip balances and totals. Debits are negative. Report the statement's currency as an ISO "
                "code (EUR, INR, USD ...; an account abroad is in its own currency, not EUR) and a booking's own "
                "currency when it shows one. "
                "Copy amounts as printed; never convert them.",
                content=blocks + [{"type": "text", "text": "Transcribe every booking."}],
                tool_name="record_transactions",
                description="Record every booking line of this bank statement.",
                schema=PDF_TXN_SCHEMA,
                max_tokens=16000,
            )
            chunks.append({"offset": offset, "out": out})
        cache.put(key, chunks)
    txns: list[Txn] = []
    n = 0
    stated = next((c for ch in chunks if (c := norm_currency(ch["out"].get("currency")))), None)
    stated = stated or detect_currency([], 0, {}, file) or "EUR"
    for chunk in chunks:
        chunk_cur = norm_currency(chunk["out"].get("currency"), stated)
        for t in chunk["out"].get("transactions", []):
            n += 1
            page = (t.get("page") or 0) + chunk["offset"]
            amt = parse_number(t.get("amount"))
            if amt is None:
                continue
            txns.append(Txn(ref=f"s{file_idx}:t{n}", file=file, row=None, date=parse_date(t.get("date")),
                            amount=amt, counterparty=t.get("counterparty", ""),
                            purpose=t.get("purpose", ""), page=page or None,
                            currency=norm_currency(t.get("currency"), chunk_cur) or stated))
    return txns


def load_statements(folder: Path | list[Path], *, base: Path, llm: Any, cache: Cache,
                    log: Callable[[str], None] = print, workers: int = 1) -> list[Txn]:
    folders = folder if isinstance(folder, list) else [folder]
    files = sorted(p for f in folders for p in f.glob("**/*") if p.is_file() and p.suffix.lower() in STATEMENT_EXT)

    def load(item: tuple[int, Path]) -> list[Txn]:
        i, path = item
        rel = str(path.relative_to(base)) if path.is_relative_to(base) else path.name
        if path.suffix.lower() == ".pdf":
            return load_pdf_statement(path, file=rel, file_idx=i, llm=llm, cache=cache)
        return load_tabular(path, file=rel, file_idx=i, llm=llm)

    items = list(enumerate(files, start=1))

    def report(i: int, got: list[Txn] | None, err: Exception | None) -> None:
        name = files[i].name
        log(f"  ! {name}: {err}" if err is not None else f"  {name}: {len(got or [])} transactions")

    txns: list[Txn] = []
    for got, _err in parallel_map(load, items, workers, report):  # a failed file is logged and skipped
        txns.extend(got or [])
    assign_txn_fingerprints(txns)
    return txns


# ---------------------------------------------------------------- classification
CLASSIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string"},
                    "category": {"type": "string", "enum": CATEGORY_KEYS},
                    "field": {"type": "string"},
                    "label": {"type": "string", "description": "What was bought/paid, in a few words"},
                    "reason": {"type": "string"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "needs_receipt": {"type": "boolean"},
                },
                "required": ["ref", "category", "field", "label", "reason", "confidence", "needs_receipt"],
            },
        }
    },
    "required": ["candidates"],
}

CLASSIFY_SYSTEM = """You review bank transactions of an employee in Germany for tax year {year}. Pick only bookings that may matter for the income tax return prepared in Taxfix:
work equipment, training/certification/exam fees, professional literature, union or professional association fees, job application costs, work travel, public transport tickets used for commuting, donations, insurance premiums (liability, disability, accident, risk life, private pension), craftsman or household-service invoices paid by transfer, privately paid medical costs, tax software or tax advice fees, church tax payments, wage-replacement benefits received (Arbeitslosengeld, Krankengeld, Elterngeld).
Amounts are in EUR unless a currency code follows them (e.g. -48250.00 INR); never treat such an amount as euros.
Ignore everything else: groceries, rent, salary, transfers between own accounts, entertainment subscriptions, cash withdrawals.
Never classify these as income: payouts from a blocked account (Sperrkonto: Fintiba, Expatrio, Coracle …), money received from family, transfers between own accounts.
If the person was in a second degree (master's after a completed first degree) this year, study costs are relevant: tuition, Semesterbeitrag, uni-assist/APS fees, study materials, travel to university, relocation to the study location, interest on study loans.
Transfers to relatives abroad may be support payments (Unterhalt) — return them with field support_relatives_abroad and needs_receipt=true.
An ambiguous booking (an Amazon order with no item named) may be returned with low confidence and needs_receipt=true; the human decides. Never invent bookings: every ref must be one of the given refs.

About this person in {year}: {context}

Catalog:
{catalog}"""


def _with_conversion_note(note: str | None, currency: str) -> str | None:
    if currency == "EUR":
        return note or None
    return f"{note + ' — ' if note else ''}amount is in {currency}, not EUR: conversion to EUR needed before use"


def _cand_key(t: Txn, llm: Any, tax_year: int, context: str) -> str:
    return Cache.key(t.fp, CLASSIFY_VERSION, "classify-txn", llm.cfg.extract_model, str(tax_year), context)


def classify_transactions(txns: list[Txn], llm: Any, *, tax_year: int, cache: Cache,
                          context: str = "", workers: int = 1) -> list[Fact]:
    """Facts for the bookings the model flags. The answer for each booking (flagged or not) is cached
    under the booking's fingerprint, so a new statement file only sends its own bookings to the model."""
    assign_txn_fingerprints(txns)
    system = CLASSIFY_SYSTEM.format(year=tax_year, catalog=catalog_text(),
                                    context=context or "no profile yet (run `advise` first for better results)")
    answers: dict[str, dict | None] = {}  # fingerprint -> candidate dict, None = not relevant
    todo: list[Txn] = []
    for t in txns:
        hit = cache.get(_cand_key(t, llm, tax_year, context))
        if hit is not None and "candidate" in hit:
            answers[t.fp] = hit["candidate"]
        else:
            todo.append(t)
    todo.sort(key=lambda t: (t.date.isoformat() if t.date else "", t.fp))

    def classify(batch: list[Txn]) -> list[tuple[Txn, dict | None]]:
        by_ref = {t.ref: t for t in batch}
        body = "\n".join(t.line() for t in batch)
        out = llm.structured(
            system=system,
            content=[{"type": "text", "text": "ref|date|amount (EUR unless a code follows)|counterparty|purpose\n" + body}],
            tool_name="record_candidates",
            description="Return only the bookings that may be relevant for the tax return.",
            schema=CLASSIFY_SCHEMA,
            max_tokens=8000,
        )
        picked: dict[str, dict] = {}
        for c in out.get("candidates", []):
            ref = c.get("ref", "")
            if ref in by_ref:  # a ref that isn't in this batch is invented: drop it
                picked.setdefault(ref, {k: v for k, v in c.items() if k != "ref"})
        res = [(t, picked.get(t.ref)) for t in batch]
        for t, cand in res:
            cache.put(_cand_key(t, llm, tax_year, context), {"candidate": cand})
        return res

    batches = [todo[s:s + CLASSIFY_BATCH] for s in range(0, len(todo), CLASSIFY_BATCH)]
    for res, err in parallel_map(classify, batches, workers):
        if err is not None:
            raise err
        assert res is not None
        for t, cand in res:
            answers[t.fp] = cand

    facts: list[Fact] = []
    for t in txns:  # file order, whatever order they were classified in
        c = answers.get(t.fp)
        if not c:
            continue
        fld = c.get("field") or "other"
        locator = f"row {t.row}" if t.row else (f"page {t.page}" if t.page else t.ref)
        facts.append(Fact(
            category=c.get("category") or default_category(fld),
            field=fld,
            label=c.get("label") or default_label(fld),
            value=round(abs(t.amount), 2),
            unit=t.currency,
            date=t.date.isoformat() if t.date else None,
            tax_year=t.date.year if t.date else tax_year,
            sources=[Source(file=t.file, page=t.page, locator=locator,
                            quote=f"{t.counterparty} | {t.purpose}"[:200])],
            origin="statement",
            confidence=float(c.get("confidence") or 0.0),
            needs_receipt=bool(c.get("needs_receipt")),
            notes=_with_conversion_note(c.get("reason"), t.currency),
            fingerprint=t.fp,
        ))
    return facts
