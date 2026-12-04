"""Markdown report of an estimate."""
from __future__ import annotations

from .context import eur
from .core import TAX_NOT_COMPUTED
from .types import Estimate

FOOTER = ("Estimate only, computed from your inputs with the simplifications listed. Not tax advice. "
          "The Finanzamt's assessment (Bescheid) is binding.")

_LEVELS = (("steuerberater", "Have a Steuerberater look at this"), ("check", "Please check"), ("info", "Good to know"))


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _headline(est: Estimate) -> list[str]:
    if any(f.topic == TAX_NOT_COMPUTED for f in est.flags):
        balance = "not computed (tariff not verified for this year)"
    else:
        balance = (f"refund expected: {eur(est.balance)}" if est.balance > 0
                   else f"additional payment expected: {eur(-est.balance)}" if est.balance < 0
                   else "no balance")
    rows = [
        ("Gesamtbetrag der Einkünfte", eur(est.gde)),
        ("Zu versteuerndes Einkommen (zvE)", eur(est.zve)),
        ("Tarifliche Einkommensteuer", eur(est.tariff_tax)),
        ("Festzusetzende Einkommensteuer", eur(est.income_tax)),
        ("Solidaritätszuschlag", eur(est.soli)),
        ("Church tax", eur(est.church_tax)),
        ("Capital tax balance (+ due / − refund)", eur(est.capital_tax)),
        ("Withheld (wage tax, Soli, church tax)", eur(est.withheld)),
        ("Balance", balance),
    ]
    if est.loss_carryforward:
        rows.append(("Loss to carry forward", eur(est.loss_carryforward)))
    if est.child_allowance_used:
        rows.append(("Child allowances", "deducted (better than Kindergeld)"))
    out = ["| | |", "|---|---:|"]
    out += [f"| {k} | {v} |" for k, v in rows]
    return out


def render_markdown(est: Estimate, comparison: dict | None = None) -> str:
    filing = "joint assessment" if est.filing == "joint" else "single assessment"
    lines = [f"# Income tax estimate {est.year} ({filing})", ""]
    lines += _headline(est)
    lines += ["", "## Computation", "", "| Step | Amount | Basis |", "|---|---:|---|"]
    for s in est.steps:
        lines.append(f"| {_cell(s.label)} | {eur(s.amount)} | {_cell(s.basis)} |")
    if comparison:
        joint, separate = comparison["joint"], comparison["separate"]
        lines += ["", "## Joint vs. separate assessment", "",
                  "| | Joint | Separate (A + B) |", "|---|---:|---:|"]

        def both(attr: str) -> str:
            return eur(sum(getattr(e, attr) for e in separate))
        for label, attr in (("zvE", "zve"), ("Income tax", "income_tax"), ("Soli", "soli"),
                            ("Church tax", "church_tax"), ("Capital tax balance", "capital_tax"),
                            ("Balance", "balance")):
            lines.append(f"| {label} | {eur(getattr(joint, attr))} | {both(attr)} |")
        lower = "Joint assessment" if comparison["better"] == "joint" else "Separate assessment"
        lines += ["", f"{lower} gives the lower total tax, by {eur(comparison['difference'])}. "
                  "This is a comparison of the estimates, not a recommendation."]
    if est.flags:
        lines += ["", "## Flags"]
        for level, title in _LEVELS:
            group = [f for f in est.flags if f.level == level]
            if group:
                lines += ["", f"### {title}", ""]
                for f in group:
                    basis = f" ({f.basis})" if f.basis else ""
                    lines.append(f"- **{f.topic}:** {f.message}{basis}")
    if est.simplifications:
        lines += ["", "## Simplifications", ""]
        lines += [f"- {s}" for s in est.simplifications]
    lines += ["", "---", "", FOOTER, ""]
    return "\n".join(lines)
