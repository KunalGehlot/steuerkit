"""Ids, review decisions and model answers survive re-ingests that add files or change context."""
import json

from fakes import FakeStructuredLLM
from test_ingest_review import doc_handler, setup

from steuerkit.ingest.pipeline import run_ingest
from steuerkit.ledger import Ledger

HEAD = "Buchung;Valuta;Auftraggeber/Empfänger;Buchungstext;Verwendungszweck;Saldo;Währung;Betrag;Währung\n"
RULES = {"Cyberport": ("work_expenses", "work_equipment"), "Thalia": ("work_expenses", "professional_literature"),
         "Udemy": ("work_expenses", "training_costs"), "Spende": ("donations", "donations")}


class Stmt:
    """Classifies by counterparty keyword; remembers every booking line the model was shown."""

    def __init__(self, rules=RULES):
        self.rules, self.seen = rules, []

    def __call__(self, content):
        out = []
        for line in content[0]["text"].splitlines()[1:]:
            ref, _d, _a, cp, _p = line.split("|")
            self.seen.append(line)
            for key, (cat, fld) in self.rules.items():
                if key in cp:
                    out.append({"ref": ref, "category": cat, "field": fld, "label": f"{key} {ref}", "reason": "x",
                                "confidence": 0.7, "needs_receipt": False})
        return {"candidates": out}


def make_llm(stmt, docs=doc_handler):
    return FakeStructuredLLM({"record_document_facts": docs, "record_candidates": stmt})


def ingest(cfg, stmt, docs=doc_handler):
    logs = []
    led = run_ingest(cfg, make_llm(stmt, docs), log=logs.append)
    return led, logs


def stmt_facts(led):
    return {f.id: (f.value, f.date, f.status, f.label) for f in led.facts if f.origin == "statement"}


def add_file(cfg, name, rows):
    (cfg.base_dir / "input/2025/statements" / name).write_text(HEAD + rows, encoding="utf-8")


def test_adding_a_statement_file_changes_nothing_in_the_first_file(tmp_path):
    cfg = setup(tmp_path)
    led, _ = ingest(cfg, Stmt())
    by_label = {f.field: f for f in led.facts if f.origin == "statement"}
    by_label["professional_literature"].status = "confirmed"
    by_label["work_equipment"].value = 380.0  # edited in review
    led.save(cfg.ledger_path)
    before = {f.id: (f.value, f.date, f.status) for f in led.facts}

    stmt = Stmt()
    # sorts before ing.csv, so every file index and row ref of the first file changes
    add_file(cfg, "aaa.csv", "02.02.2025;02.02.2025;Udemy;Kartenzahlung;Kurs;1,00;EUR;-19,99;EUR\n"
                             "03.02.2025;03.02.2025;Rewe;Kartenzahlung;Essen;1,00;EUR;-5,00;EUR\n")
    led2, logs = ingest(cfg, stmt)

    after = {f.id: (f.value, f.date, f.status) for f in led2.facts}
    for fid, state in before.items():
        assert after[fid] == state
    new = [f for f in led2.facts if f.id not in before]
    assert [(f.field, f.value) for f in new] == [("training_costs", 19.99)]
    assert new[0].id == "S003"
    # only the new file's bookings went to the model
    assert len(stmt.seen) == 2 and all("Udemy" in l or "Rewe" in l for l in stmt.seen)
    assert not any("dropped" in l for l in logs)


def test_classification_is_cached_per_booking_not_per_batch(tmp_path):
    cfg = setup(tmp_path)
    ingest(cfg, Stmt())
    add_file(cfg, "zzz.csv", "02.02.2025;02.02.2025;Udemy;Kartenzahlung;Kurs;1,00;EUR;-19,99;EUR\n")
    stmt = Stmt()
    ingest(cfg, stmt)
    assert len(stmt.seen) == 1
    again = Stmt()
    ingest(cfg, again)
    assert again.seen == []  # also the unflagged bookings are remembered


def test_changed_context_keeps_ids_of_identical_document_facts(tmp_path):
    cfg = setup(tmp_path)
    led, _ = ingest(cfg, Stmt())
    gross = next(f for f in led.facts if f.field == "gross_wage")
    gross.status = "confirmed"
    led.save(cfg.ledger_path)
    ids = {f.field: f.id for f in led.facts if f.origin == "document"}

    def changed(content):  # same figures, other order, other quotes/locators, plus one new line
        out = doc_handler(content)
        if "lstb" in content[-1]["text"]:
            out["facts"] = [dict(x, quote="Zeile neu " + x["quote"], locator="Z.9") for x in reversed(out["facts"])]
            out["facts"].append({"field": "church_tax", "category": "special_expenses", "label": "Kirchensteuer",
                                 "value": 190.5, "unit": "EUR", "page": 1, "quote": "Kirchensteuer", "confidence": 0.9})
        return out

    cfg.profile = {"flags": {"supports_relatives": True}}  # the context text changes -> everything re-extracted
    stmt = Stmt()
    led2, _ = ingest(cfg, stmt, docs=changed)
    assert len(stmt.seen) == 2  # the context is part of the classification key too
    for f in led2.facts:
        if f.origin == "document" and f.field in ids:
            assert f.id == ids[f.field]
    assert next(f for f in led2.facts if f.field == "gross_wage").status == "confirmed"
    church = next(f for f in led2.facts if f.field == "church_tax")
    assert int(church.id[1:]) > max(int(i[1:]) for i in ids.values())


def test_twin_bookings_get_distinct_stable_ids(tmp_path):
    cfg = setup(tmp_path)
    twin = "10.04.2025;10.04.2025;Udemy;Kartenzahlung;Kurs;1,00;EUR;-19,99;EUR\n"
    add_file(cfg, "twins.csv", twin * 2)
    led, _ = ingest(cfg, Stmt())
    twins = [f for f in led.facts if f.label.startswith("Udemy")]
    assert len(twins) == 2 and twins[0].id != twins[1].id
    assert twins[0].fingerprint != twins[1].fingerprint
    twins[1].status = "rejected"
    led.save(cfg.ledger_path)
    state = {f.id: (f.sources[0].locator, f.status) for f in twins}

    add_file(cfg, "aaa.csv", "02.02.2025;02.02.2025;Thalia;Kartenzahlung;Buch;1,00;EUR;-9,00;EUR\n")
    led2, _ = ingest(cfg, Stmt())
    assert {f.id: (f.sources[0].locator, f.status) for f in led2.facts if f.label.startswith("Udemy")} == state


def test_ledger_without_fingerprints_keeps_its_ids(tmp_path):
    cfg = setup(tmp_path)
    led, _ = ingest(cfg, Stmt())
    ids = {f.id: (f.field, f.value, f.status) for f in led.facts}
    edited = next(f for f in led.facts if f.field == "professional_literature")
    edited.value = 40.0
    ids[edited.id] = (edited.field, 40.0, edited.status)
    moved = next(f for f in led.facts if f.field == "work_equipment")
    moved.sources[0].locator = "row 99"  # exact key no longer matches; (file, date, value, unit) still does
    led.save(cfg.ledger_path)
    raw = json.loads(cfg.ledger_path.read_text())  # what an old ledger looks like
    raw.pop("issued_ids"), raw.pop("id_high")
    for f in raw["facts"]:
        f.pop("fingerprint")
    cfg.ledger_path.write_text(json.dumps(raw))

    led2, _ = ingest(cfg, Stmt())
    assert {f.id: (f.field, f.value, f.status) for f in led2.facts} == ids
    assert all(f.fingerprint for f in led2.facts if f.origin != "user")
    assert led2.issued_ids and led2.id_high["S"] == 2


def test_ids_are_never_reused_and_come_back_with_their_booking(tmp_path):
    cfg = setup(tmp_path)
    led, _ = ingest(cfg, Stmt())
    last = max((f for f in led.facts if f.origin == "statement"), key=lambda f: f.id)
    assert last.id == "S002"
    led.save(cfg.ledger_path)

    # a new profile changes the context, the model stops flagging the book: its fact is dropped and logged
    cfg.profile = {"flags": {"supports_relatives": True}}
    led2, logs = ingest(cfg, Stmt({"Cyberport": RULES["Cyberport"]}))
    assert [f.id for f in led2.facts if f.origin == "statement"] == ["S001"]
    assert any("dropped S002" in l for l in logs)

    # a new booking must not take S002
    add_file(cfg, "new.csv", "02.02.2025;02.02.2025;Udemy;Kartenzahlung;Kurs;1,00;EUR;-19,99;EUR\n")
    led3, _ = ingest(cfg, Stmt({"Cyberport": RULES["Cyberport"], "Udemy": RULES["Udemy"]}))
    assert sorted(f.id for f in led3.facts if f.origin == "statement") == ["S001", "S003"]
    assert Ledger.model_validate_json(cfg.ledger_path.read_text()).id_high["S"] == 3

    # when the book is flagged again (old context, cached answers) it gets its old id back
    cfg.profile = {}
    led4, _ = ingest(cfg, Stmt())
    book = next(f for f in led4.facts if f.field == "professional_literature")
    assert book.id == "S002" and book.value == 49.9
    assert sorted(f.id for f in led4.facts if f.origin == "statement") == ["S001", "S002", "S003"]
