from pathlib import Path

from fakes import FakeStructuredLLM

from steuerkit.ingest.cache import NullCache
from steuerkit.ingest.statements import classify_transactions, load_tabular

ING = """Umsatzanzeige;Datei erstellt am: 05.01.2026 10:00
;Letztes Update: aktuell

IBAN;DE12 5001 0517 0000 0000 00
Kontoname;Girokonto
Bank;ING
Zeitraum;01.01.2025 - 31.12.2025
Saldo;4.210,77;EUR

Buchung;Valuta;Auftraggeber/Empfänger;Buchungstext;Verwendungszweck;Saldo;Währung;Betrag;Währung
14.03.2025;14.03.2025;AMAZON EU S.A R.L.;Lastschrift;302-1234567 Logitech MX Keys;5.000,00;EUR;-129,99;EUR
28.03.2025;28.03.2025;MUSTER GMBH;Gehalt/Rente;Lohn Maerz;9.129,99;EUR;4.000,00;EUR
02.04.2025;02.04.2025;Microsoft Ireland;Lastschrift;Zertifizierungsprüfung;8.964,99;EUR;-165,00;EUR
"""

DKB = '''"Kontonummer:";"DE00 1203 0000 0000 0000 00";
"Von:";"01.01.2025";
"Buchungsdatum";"Wertstellung";"Status";"Zahlungspflichtige*r";"Zahlungsempfänger*in";"Verwendungszweck";"Umsatztyp";"IBAN";"Betrag (€)";"Gläubiger-ID";"Mandatsreferenz";"Kundenreferenz"
"10.05.25";"10.05.25";"Gebucht";"Max";"Deutsche Bahn";"Deutschlandticket Mai";"Ausgang";"DE00";"-58,00";"";"";""
'''

SPARKASSE_SOLL_HABEN = """Buchungstag;Text;Empfänger;Soll;Haben
01.06.2025;Spende;Ärzte ohne Grenzen;50,00;
02.06.2025;Erstattung;Finanzamt;;312,45
"""


def write(tmp_path: Path, name: str, text: str, enc: str = "utf-8") -> Path:
    p = tmp_path / name
    p.write_bytes(text.encode(enc))
    return p


def test_ing_export_skips_metadata_and_ignores_saldo(tmp_path):
    txns = load_tabular(write(tmp_path, "ing.csv", ING, "cp1252"), file="ing.csv", file_idx=1, llm=None)
    assert [t.amount for t in txns] == [-129.99, 4000.0, -165.0]
    assert txns[0].counterparty == "AMAZON EU S.A R.L."
    assert "Logitech MX Keys" in txns[0].purpose and "Lastschrift" in txns[0].purpose
    assert str(txns[0].date) == "2025-03-14"
    assert txns[0].ref == "s1:r11"  # line 11 of the file


def test_dkb_export_two_digit_year_and_two_party_columns(tmp_path):
    txns = load_tabular(write(tmp_path, "dkb.csv", DKB), file="dkb.csv", file_idx=2, llm=None)
    assert len(txns) == 1
    t = txns[0]
    assert t.amount == -58.0 and str(t.date) == "2025-05-10"
    assert "Deutsche Bahn" in t.counterparty and "Deutschlandticket" in t.purpose


def test_soll_haben_columns(tmp_path):
    txns = load_tabular(write(tmp_path, "s.csv", SPARKASSE_SOLL_HABEN), file="s.csv", file_idx=3, llm=None)
    assert [t.amount for t in txns] == [-50.0, 312.45]


def test_classification_keeps_only_real_refs(tmp_path):
    txns = load_tabular(write(tmp_path, "ing.csv", ING), file="ing.csv", file_idx=1, llm=None)

    def handler(content):
        body = content[0]["text"]
        assert "s1:r11|2025-03-14|-129.99|AMAZON" in body
        return {"candidates": [
            {"ref": "s1:r11", "category": "work_expenses", "field": "work_equipment", "label": "Tastatur",
             "reason": "keyboard, likely for work", "confidence": 0.6, "needs_receipt": True},
            {"ref": "s1:r13", "category": "work_expenses", "field": "training_costs", "label": "Zertifizierungsprüfung",
             "reason": "certification exam", "confidence": 0.9, "needs_receipt": False},
            {"ref": "s9:r99", "category": "other", "field": "other", "label": "invented",
             "reason": "x", "confidence": 1, "needs_receipt": False},
        ]}

    llm = FakeStructuredLLM({"record_candidates": handler})
    facts = classify_transactions(txns, llm, tax_year=2025, cache=NullCache())
    assert [(f.field, f.value) for f in facts] == [("work_equipment", 129.99), ("training_costs", 165.0)]
    assert facts[0].sources[0].locator == "row 11" and facts[0].needs_receipt
    assert all(f.origin == "statement" and f.status == "proposed" for f in facts)


# ---------------------------------------------------------------- legacy .xls (banks abroad, India preset)
import pytest  # noqa: E402

XLS_META = [["Account Name: TEST USER"], ["Statement of Account from 01/04/23 to 31/03/24"], [""]]
XLS_HEAD = ["Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]
XLS_ROWS = [
    ["05/04/23", "UPI-GROCER", "123", "1,25,000.00", "", "9,00,000.00"],
    ["06/04/2023", "SALARY", "124", "", "2,50,000.50", "11,50,000.50"],
]


def _check_inr(txns):
    assert len(txns) == 2
    assert all(t.currency == "INR" for t in txns)
    assert [(t.date.isoformat(), t.amount) for t in txns] == [("2023-04-05", -125000.0), ("2023-04-06", 250000.5)]


def test_xls_real_biff(tmp_path):
    xlwt = pytest.importorskip("xlwt")
    wb = xlwt.Workbook()
    ws = wb.add_sheet("s")
    for r, row in enumerate(XLS_META + [["HDFC BANK"], XLS_HEAD] + XLS_ROWS):
        for c, v in enumerate(row):
            ws.write(r, c, v)
    p = tmp_path / "hdfc.xls"
    wb.save(str(p))
    _check_inr(load_tabular(p, file="hdfc.xls", file_idx=1, llm=None))


def test_xls_html_table(tmp_path):
    rows = XLS_META + [XLS_HEAD] + XLS_ROWS
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    p = tmp_path / "icici.xls"
    p.write_text(f"<html><body><table>{body}</table></body></html>")
    _check_inr(load_tabular(p, file="icici.xls", file_idx=1, llm=None))


def test_xls_tab_separated(tmp_path):
    rows = [["HDFC BANK"]] + XLS_META + [XLS_HEAD] + XLS_ROWS
    p = tmp_path / "hdfc_tsv.xls"
    p.write_text("\n".join("\t".join(r) for r in rows))
    _check_inr(load_tabular(p, file="hdfc_tsv.xls", file_idx=1, llm=None))


def test_xls_sbi_tab_separated(tmp_path):
    lines = [
        "Account Name       :                \tMr. Test User",
        "Address            :\t1 Example Street",
        "                                    \tSample Town",
        "Account Description:\tSAVING BANK",
        "IFS (Indian Financial System) Code         :\tSBIN0000001",
        "Balance on 1 Apr 2023        :\t50,000.00",
        "Start Date          :\t1 Apr 2023",
        "End Date            :\t31 Mar 2024",
        "Txn Date\tValue Date\tDescription\tRef No./Cheque No.\t        Debit\tCredit\tBalance\t",
        "1 Apr 2023\t1 Apr 2023\t   BY TRANSFER-INB IMPS--\tREF001 \t \t1,00,000.00\t1,50,000.00",
        "05-04-2023\t05-04-2023\t   TO TRANSFER-UPI/DR/1--\tTRANSFER TO 1\t10,000.00\t \t1,40,000.00",
    ]
    p = tmp_path / "sbi-1234_FY2023-24 statement.xls"
    p.write_text("\n".join(lines))
    t = load_tabular(p, file=p.name, file_idx=1, llm=None)
    assert [(x.date.isoformat(), x.amount, x.currency) for x in t] == [
        ("2023-04-01", 100000.0, "INR"), ("2023-04-05", -10000.0, "INR")]
    assert "UPI/DR" in t[1].purpose
