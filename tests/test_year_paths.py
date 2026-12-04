from steuerkit.config import Config
from steuerkit.ingest.statements import load_statements

CSV = "Datum;Betrag;Verwendungszweck\n14.03.2023;-10,00;Test\n"


def test_year_placeholder_follows_tax_year(tmp_path):
    cfg = Config(base_dir=tmp_path, tax_year=2025)
    assert cfg.documents_dir == tmp_path / "input/2025/documents"
    cfg.tax_year = 2023  # what --year does
    assert cfg.documents_dir == tmp_path / "input/2023/documents"
    assert cfg.statements_dir == tmp_path / "input/2023/statements"
    assert cfg.work_dir == tmp_path / "work/2023"


def test_paths_without_placeholder_still_work(tmp_path):
    cfg = Config.model_validate({"base_dir": tmp_path, "tax_year": 2023,
                                 "paths": {"statements": "input/statements", "documents": "docs"}})
    assert cfg.statements_dir == tmp_path / "input/statements"
    assert cfg.all_statements_dirs == [tmp_path / "input/statements"]
    assert cfg.documents_dir == tmp_path / "docs"


def test_all_statements_dirs_globs_every_year(tmp_path):
    for name in ("2023", "2024", "notes", "20x5"):
        (tmp_path / "input" / name / "statements").mkdir(parents=True)
    (tmp_path / "input/2022").mkdir()  # year folder without statements: skipped
    cfg = Config(base_dir=tmp_path, tax_year=2024)
    assert cfg.all_statements_dirs == [tmp_path / "input/2023/statements", tmp_path / "input/2024/statements"]


def test_load_statements_reads_several_folders_with_distinct_refs(tmp_path):
    dirs = []
    for y in ("2023", "2024"):
        d = tmp_path / "input" / y / "statements"
        d.mkdir(parents=True)
        (d / "bank.csv").write_text(CSV, encoding="utf-8")
        dirs.append(d)
    txns = load_statements(dirs, base=tmp_path, llm=None, cache=None, log=lambda s: None)
    assert len(txns) == 2 and len({t.ref for t in txns}) == 2
