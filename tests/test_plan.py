from steuerkit.ledger import Fact, Ledger, Source
from steuerkit.plan import parse_plan, run_plan, value_matches

PLAN = """# guide
| id | label | value | do | reason |
|---|---|---|---|---|
| D001 | Chair | 37.99 EUR | confirm | ok |
| D002 | Dup \\| chair | 37.99 EUR | confirm | first said confirm |
| D003 | Laptop repair | 874.40 EUR | edit → 437.20 | 50 % |
| D004 | Big fee | 4,000.00 EUR | reject | netted |
| D005 | Name | Max Mustermann | confirm | name |
| D006 | Phone | 12.00 EUR | confirm | wrong value in the plan |
| D007 | Hmm | 5.00 EUR | skip | later |
| D099 | Ghost | 1.00 EUR | confirm | not in ledger |
| U001 | Familienstand | ledig | reject | never touch |
| D009 | Flight | 41,250 INR | confirm | ok |

## Later section
| id | label | value | do | reason |
|---|---|---|---|---|
| D002 | Dup chair | 37.99 EUR | reject | override: same payment as D001 |
"""


def make() -> Ledger:
    led = Ledger(tax_year=2024)
    src = [Source(file="x.pdf")]

    def add(id_, value, unit, origin="document", status="proposed", label="x"):
        led.adopt(Fact(id=id_, label=label, value=value, unit=unit, sources=src, origin=origin, status=status))

    add("D001", 37.99, "EUR"); add("D002", 37.99, "EUR"); add("D003", 874.4, "EUR")
    add("D004", 4000.0, "EUR"); add("D005", "Max Mustermann", "text"); add("D006", 13.0, "EUR")
    add("D007", 5.0, "EUR"); add("D008", 9.0, "EUR"); add("D009", 41250, "INR")
    add("U001", "ledig", "text", origin="user", status="confirmed")
    led.open_questions = ["q?"]
    return led


def test_parse_last_row_wins():
    res = parse_plan(PLAN)
    assert res.rows["D002"].action == "reject" and res.overridden == [("D002", 5, 18)]
    assert res.rows["D003"].new_value == "437.20"


def test_value_matches_loose():
    f = Fact(value="Musterstraße 1, 12345 Musterstadt", unit="text")
    assert value_matches(f, "musterstraße 1, 12345  musterstadt")
    assert value_matches(Fact(value=37.991, unit="EUR"), "37.99 EUR")
    assert not value_matches(Fact(value=13.0, unit="EUR"), "12.00 EUR")
    long = Fact(value="Beispiel Services GmbH, Musterstadt", unit="text")
    assert value_matches(long, "Beispiel Services GmbH, Muster")
    assert not value_matches(long, "Beispiel Other")
    assert value_matches(Fact(value="455191", unit="text"), "(Matrikelnr.)")


def test_apply(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(PLAN)
    led, out, saved, asked = make(), [], [], []
    n = run_plan(led, p, lambda: saved.append(1), inp=lambda q: asked.append(q) or "y", out=out.append)
    text = "\n".join(out)
    assert n == 6 and asked == ["Apply these 6 decisions? [y/N] "] and saved
    st = {f.id: f.status for f in led.facts}
    assert st["D001"] == "confirmed" and st["D002"] == "rejected" and st["D004"] == "rejected"
    assert st["D005"] == "confirmed" and st["D009"] == "confirmed"
    assert st["D006"] == "proposed" and st["D007"] == "proposed" and st["D008"] == "proposed"
    d3 = led.get("D003")
    assert d3.value == 437.2 and d3.status == "confirmed" and "value edited per plan" in d3.notes
    assert led.get("U001").status == "confirmed" and led.get("U001").value == "ledig"
    assert "D006: plan says '12.00 EUR'" in text and "D099" in text and "874.40 EUR -> 437.2" in text
    assert "D008" in text and "your own facts: U001" in text
    assert led.open_questions == ["q?"]


def test_default_no_changes_nothing(tmp_path):
    p = tmp_path / "plan.md"
    p.write_text(PLAN)
    led, saved = make(), []
    assert run_plan(led, p, lambda: saved.append(1), inp=lambda q: "", out=lambda s: None) == 0
    assert not saved and all(f.status == "proposed" for f in led.facts if f.origin != "user")


def test_plan_number_reads_german_and_english_formats():
    from steuerkit.plan import _plan_number
    assert _plan_number("663,30") == 663.30
    assert _plan_number("1.234,56") == 1234.56
    assert _plan_number("1234.56") == 1234.56
    assert _plan_number("1,234.56") == 1234.56
    assert _plan_number("`89,00 EUR`") == 89.0
