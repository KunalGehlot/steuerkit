"""Persona demos: synthetic returns run through the real estimator, offline, with self-checks on the outcome.

Each persona is a packaged `TaxReturn` YAML (one or more years). For every return `run_personas` writes
`<out>/<persona>/<year>/return.yaml` and `estimate.md`, prints a summary table and checks real behaviour of the
estimator (loss year, splitting, § 35a, Progressionsvorbehalt, business income, itemised Werbungskosten).
"""
from __future__ import annotations

import re
from importlib import resources
from pathlib import Path
from typing import Callable

import yaml

from steuerkit.config import DEFAULT_SENSITIVE_VALUE_PATTERNS
from steuerkit.estimate import Estimate, compare_filing, estimate, render_markdown
from steuerkit.model import TaxReturn, dump_return

PERSONAS = ("single-employee", "family", "student-second-degree", "freelance-side-income")
_FILES = {
    "single-employee": ["single-employee"],
    "family": ["family"],
    "student-second-degree": ["student-second-degree-2023", "student-second-degree-2024"],
    "freelance-side-income": ["freelance-side-income"],
}
FOOTER_START = "Estimate only, computed from your inputs"

Result = tuple[str, bool, str]
PackageHook = Callable[[TaxReturn, Path], list[Path]]


def load_persona(name: str) -> list[TaxReturn]:
    """The returns of persona `name`, oldest year first."""
    if name not in _FILES:
        raise ValueError(f"unknown persona {name!r}; choose from {', '.join(PERSONAS)}")
    root = resources.files("steuerkit.demo").joinpath("fixtures", "personas")
    rets = [TaxReturn.model_validate(yaml.safe_load(root.joinpath(f"{f}.yaml").read_text(encoding="utf-8")))
            for f in _FILES[name]]
    return sorted(rets, key=lambda r: r.year)


def _identifier_patterns() -> list[re.Pattern[str]]:
    """The default sensitive-value patterns (anchored, for one typed value) turned into searches over free text."""
    found = []
    for p in DEFAULT_SENSITIVE_VALUE_PATTERNS:
        core = p.removeprefix("^").removesuffix("$")
        if core == "@":
            found.append(re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"))
        else:
            found.append(re.compile(rf"(?<![\w/.,-]){core}(?!\w|[/.,-]\w)"))
    return found


def _has(est: Estimate, *words: str) -> bool:
    return any(all(w in s.label for w in words) for s in est.steps)


def _flags(est: Estimate, level: str) -> list:
    return [f for f in est.flags if f.level == level]


def _checks(name: str, ests: dict[int, Estimate], rets: dict[int, TaxReturn], comps: dict[int, dict]) -> list[Result]:
    res: list[Result] = []

    def add(what: str, ok: bool, detail: str = "") -> None:
        res.append((f"{name}: {what}", bool(ok), detail))

    if name == "single-employee":
        (y, e), = ests.items()
        add("no Steuerberater flags", not _flags(e, "steuerberater"), str([f.topic for f in e.flags]))
        add("itemised Werbungskosten beat the Pauschbetrag",
            _has(e, "Werbungskosten (Anlage N, itemised") and not _has(e, "Arbeitnehmer-Pauschbetrag"))
    elif name == "family":
        (y, e), = ests.items()
        comp = comps.get(y)
        add("joint return uses the splitting tariff", e.filing == "joint" and _has(e, "Splittingtarif"))
        add("comparison offers joint and separate assessment",
            bool(comp) and comp["better"] in ("joint", "separate") and len(comp["separate"]) == 2)
        add("§ 35a reduction step present", _has(e, "§ 35a reduction"))
        add("Progressionsvorbehalt step present", _has(e, "Progressionsvorbehalt"))
        add("child allowance decision step present", _has(e, "Günstigerprüfung", "child allowances"))
    elif name == "student-second-degree":
        e23, e24 = ests[2023], ests[2024]
        add("2023 closes with a loss to carry forward", e23.loss_carryforward > 0, str(e23.loss_carryforward))
        add("2023 zvE is 0", e23.zve == 0, str(e23.zve))
        add("2023 explains the Verlustfeststellung",
            any(f.level == "info" and "Verlustfeststellung" in f.message for f in e23.flags))
        add("2024 file carries the loss computed for 2023",
            rets[2024].persons[0].loss_carryforward == e23.loss_carryforward,
            f"{rets[2024].persons[0].loss_carryforward} vs {e23.loss_carryforward}")
        loss = rets[2024].persons[0].loss_carryforward
        add("2024 deducts the carried loss before Sonderausgaben",
            any(s.label.startswith("Verlustabzug") and s.amount == -loss for s in e24.steps)
            and e24.einkommen <= e24.gde - loss, f"GdE {e24.gde}, Einkommen {e24.einkommen}, loss {loss}")
    elif name == "freelance-side-income":
        (y, e), = ests.items()
        add("business profit step present", _has(e, "Profit (Anlage S"))
        add("business income raises a 'check' flag", any(f.topic == "Business income" for f in _flags(e, "check")))
    return res


def _summary(rows: list[tuple[str, Estimate]], out: Callable[[str], None]) -> None:
    head = (f"{'persona':<24}{'year':>5}{'zvE':>9}{'tax':>8}{'Soli':>7}{'church':>8}{'withheld':>10}{'balance':>10}"
            f"  flags s/c/i")
    out(head)
    for name, e in rows:
        n = [len(_flags(e, lv)) for lv in ("steuerberater", "check", "info")]
        out(f"{name:<24}{e.year:>5}{e.zve:>9}{e.income_tax:>8}{e.soli:>7.0f}{e.church_tax:>8.0f}"
            f"{e.withheld:>10.0f}{e.balance:>10.0f}  {n[0]}/{n[1]}/{n[2]}")


def run_personas(out_dir: Path, names: list[str] | None = None, *, out: Callable[[str], None] = print,
                 render_packages: PackageHook | None = None) -> list[Result]:
    """Run the personas into `out_dir`; returns (check name, ok, detail) for every self-check."""
    out_dir = Path(out_dir)
    names = list(names) if names else list(PERSONAS)
    results: list[Result] = []
    rows: list[tuple[str, Estimate]] = []
    texts: dict[str, str] = {}
    for name in names:
        rets = {r.year: r for r in load_persona(name)}
        ests, comps = {}, {}
        for year, ret in rets.items():
            est = estimate(ret)
            comp = compare_filing(ret) if ret.filing == "joint" else None
            ests[year], comps[year] = est, comp
            folder = out_dir / name / str(year)
            folder.mkdir(parents=True, exist_ok=True)
            dump_return(ret, folder / "return.yaml")
            md = render_markdown(est, comp)
            (folder / "estimate.md").write_text(md, encoding="utf-8")
            texts[f"{name}/{year}/estimate.md"] = md
            texts[f"{name}/{year}/return.yaml"] = (folder / "return.yaml").read_text(encoding="utf-8")
            rows.append((name, est))
            results.append((f"{name} {year}: estimate.md ends with the 'Not tax advice' footer",
                            FOOTER_START in md.rstrip().splitlines()[-1] and "Not tax advice" in md, ""))
            if render_packages is not None:
                files = render_packages(ret, folder)
                out(f"  {name} {year}: {len(files)} filing package file(s)")
                for f in files:
                    out(f"    {f}")
        results += _checks(name, ests, rets, comps)
    out("Persona estimates (synthetic data):")
    _summary(rows, out)
    out("Self-checks:")
    patterns = _identifier_patterns()
    leaked = {k: sorted({m.group(0) for rx in patterns for m in rx.finditer(t)}) for k, t in texts.items()}
    leaked = {k: v for k, v in leaked.items() if v}
    results.append(("personas: no output holds an identifier-shaped value", not leaked, str(leaked)))
    return results
