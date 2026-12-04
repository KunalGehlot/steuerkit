"""Income tax, Solidaritätszuschlag and Kirchensteuer from sourced data.

All rates, boundaries and coefficients are read from ``steuerkit/law/data``; this module
holds no statutory numbers of its own. Arithmetic is exact (``decimal``), so the only
rounding is the rounding the law prescribes.
"""

from __future__ import annotations

from decimal import ROUND_FLOOR, Decimal, localcontext
from typing import Any

from . import NotVerified, _tariff, all_params, has, value

__all__ = ["LAENDER", "church_tax", "income_tax", "soli", "soli_flat", "top_zone_from", "years_with"]

# Bundesland codes accepted by church_tax (ISO 3166-2:DE suffixes).
LAENDER: dict[str, str] = {
    "BW": "Baden-Württemberg",
    "BY": "Bayern",
    "BE": "Berlin",
    "BB": "Brandenburg",
    "HB": "Bremen",
    "HH": "Hamburg",
    "HE": "Hessen",
    "MV": "Mecklenburg-Vorpommern",
    "NI": "Niedersachsen",
    "NW": "Nordrhein-Westfalen",
    "RP": "Rheinland-Pfalz",
    "SL": "Saarland",
    "SN": "Sachsen",
    "ST": "Sachsen-Anhalt",
    "SH": "Schleswig-Holstein",
    "TH": "Thüringen",
}

_CENT = Decimal("0.01")
_HUNDRED = Decimal(100)
_TEN_THOUSAND = Decimal(10000)


def _dec(x: Any) -> Decimal:
    """Exact decimal from an int/float/str/Decimal (floats via their shortest repr)."""
    if isinstance(x, Decimal):
        return x
    if isinstance(x, bool):
        raise TypeError("expected a number, got bool")
    if isinstance(x, (int, float, str)):
        return Decimal(str(x))
    raise TypeError(f"expected a number, got {type(x).__name__}")


def _floor_euro(x: Decimal) -> Decimal:
    return x.to_integral_value(rounding=ROUND_FLOOR)


def _floor_cent(x: Decimal) -> Decimal:
    return x.quantize(_CENT, rounding=ROUND_FLOOR)


def _percent(key: str, year: int) -> Decimal:
    return _dec(value(key, year)) / _HUNDRED


def _tariff_tax(x: Decimal, year: int) -> Decimal:
    """§ 32a Abs. 1 EStG on a zvE ``x`` already rounded down to full euro."""
    t = _tariff(year)
    zones = t["zones"]
    if len(zones) != 5:
        raise ValueError(f"tariff {year}: expected 5 zones, found {len(zones)}")
    c = {k: _dec(v) for k, v in t["coefficients"].items()}
    gfb, end2, end3, end4 = (Decimal(int(zones[i]["to"])) for i in range(4))
    if x <= gfb:
        tax = Decimal(0)
    elif x <= end2:
        y = (x - gfb) / _TEN_THOUSAND
        tax = (c["zone2_a"] * y + c["zone2_b"]) * y
    elif x <= end3:
        z = (x - end2) / _TEN_THOUSAND
        tax = (c["zone3_a"] * z + c["zone3_b"]) * z + c["zone3_c"]
    elif x <= end4:
        tax = c["zone4_rate"] * x - c["zone4_sub"]
    else:
        tax = c["zone5_rate"] * x - c["zone5_sub"]
    return _floor_euro(tax)


def top_zone_from(year: int) -> int:
    """First zvE (Grundtarif, full euro) of the top tariff zone of § 32a Abs. 1 EStG for ``year``.

    Read from the sourced zone boundaries in ``data/tariff.json``. For splitting compare half the
    joint zvE. Raises :class:`steuerkit.law.NotVerified` for a year without sourced tariff data.
    """
    zones = _tariff(year)["zones"]
    return int(zones[-1]["from"])


def income_tax(zve: float, year: int, *, splitting: bool = False) -> int:
    """Tarifliche Einkommensteuer for a zu versteuerndes Einkommen.

    Legal basis: § 32a Abs. 1 EStG (Grundtarif) in the final version for ``year``; with
    ``splitting=True`` § 32a Abs. 5 EStG (Splitting-Verfahren, also Abs. 6).

    - The zvE is rounded down to full euro (§ 32a Abs. 1 Satz 1 from 2023; for 2022 via the
      definitions of y, z and x on the "auf einen vollen Euro-Betrag abgerundeten" zvE).
    - Zone boundaries and coefficients come from ``data/tariff.json``. The formulas are
      evaluated without intermediate rounding.
    - The resulting tax is rounded down to full euro ("Der sich ergebende Steuerbetrag ist
      auf den nächsten vollen Euro-Betrag abzurunden").
    - Splitting: twice the tax on half of the joint zvE; that half is again rounded down to
      full euro under Abs. 1.
    - A zvE of zero or below gives 0.

    Raises :class:`steuerkit.law.NotVerified` for a year without sourced tariff data.
    """
    _tariff(year)  # fail early for unsourced years, even for zvE <= 0
    with localcontext() as ctx:
        ctx.prec = 50
        amount = _dec(zve)
        if splitting:
            amount = amount / 2
        x = _floor_euro(amount)
        if x <= 0:
            return 0
        tax = _tariff_tax(x, year)
        return int(tax * 2 if splitting else tax)


def soli(income_tax: float, year: int, *, joint: bool = False) -> float:
    """Solidaritätszuschlag on the income tax (Bemessungsgrundlage per § 3 Abs. 2 SolZG).

    Legal basis: § 3 Abs. 3 and § 4 SolZG 1995 in the version for ``year``.

    - Nothing is due unless the Bemessungsgrundlage exceeds the Freigrenze (§ 3 Abs. 3:
      "nur zu erheben, wenn ... übersteigt"). The Freigrenze is ``soli_freigrenze_joint``
      for § 32a Abs. 5/6 cases (``joint=True``), otherwise ``soli_freigrenze_single``.
    - Above it: 5.5 % of the base (§ 4 Satz 1), but not more than 11.9 % of the amount by
      which the base exceeds the Freigrenze (Milderungszone, § 4 Satz 2).
    - "Bruchteile eines Cents bleiben außer Ansatz" (§ 4 Satz 3): the result is truncated
      to full cents.

    ``income_tax`` must already exclude tax on § 32d Abs. 3/4 capital income; use
    :func:`soli_flat` for that part.
    """
    with localcontext() as ctx:
        ctx.prec = 50
        base = _dec(income_tax)
        key = "soli_freigrenze_joint" if joint else "soli_freigrenze_single"
        freigrenze = _dec(value(key, year))
        rate = _percent("soli_rate", year)
        cap_rate = _percent("soli_milderungszone_rate", year)
        if base <= freigrenze:
            return 0.0
        amount = min(rate * base, cap_rate * (base - freigrenze))
        return float(_floor_cent(amount))


def soli_flat(capital_tax: float, *, year: int | None = None) -> float:
    """Solidaritätszuschlag on Abgeltungsteuer / § 32d Abs. 3 and 4 EStG tax.

    Legal basis: § 3 Abs. 3 Satz 2 and § 4 Satz 4 SolZG 1995 ("beträgt ungeachtet des
    Satzes 2 5,5 Prozent"): the plain rate, with no Freigrenze and no Milderungszone.
    Cent fractions are dropped (§ 4 Satz 3).

    The rate is the sourced ``soli_rate``. If ``year`` is omitted, every sourced year must
    have the same rate and the same capital-income rule entry; otherwise pass ``year``.
    """
    if year is None:
        candidates = years_with("soli_capital_income_rule")
        if not candidates:
            raise NotVerified("soli_capital_income_rule", 0)
        rates = {_percent("soli_rate", y) for y in candidates}
        if len(rates) != 1:
            raise ValueError("soli_rate differs between years; pass year=")
        rate = rates.pop()
    else:
        if not has("soli_capital_income_rule", year):
            raise NotVerified("soli_capital_income_rule", year)
        rate = _percent("soli_rate", year)
    with localcontext() as ctx:
        ctx.prec = 50
        base = _dec(capital_tax)
        if base <= 0:
            return 0.0
        return float(_floor_cent(rate * base))


def years_with(key: str) -> list[int]:
    """Years for which ``key`` has a sourced entry."""
    return sorted({p.year for p in all_params() if p.key == key})


def church_tax(base: float, year: int, land: str) -> float:
    """Kirchensteuer as the Land rate times the Bemessungsgrundlage.

    Legal basis: § 51a EStG with the Land Kirchensteuergesetz and the churches'
    Kirchensteuerbeschlüsse. ``base`` must be the income tax as § 51a Abs. 2 EStG defines it
    (after Kinderfreibetrag and BEA-Freibetrag in all cases); see the
    ``kirchensteuer_bmg_rule`` entry.

    The rate is the sourced ``kirchensteuer_rate_<land>`` entry for ``year``. Those rates
    rest on a church (EKD) statement that is not dated; official year-specific backing
    exists only for Sachsen (2022–2026) and Baden-Württemberg (2026). See the entries'
    notes.

    Not modelled (the estimator flags these):
    - Kappung (the cap at a share of the zvE);
    - local exceptions, e.g. the BW part of the Diözese Mainz;
    - Kirchgeld in glaubensverschiedener Ehe;
    - Land-specific rounding.

    The result is the unrounded product, as a float. ``land`` is a Bundesland code (see
    :data:`LAENDER`) and is case-insensitive. An unknown code raises ``ValueError``.
    """
    code = str(land).strip().upper()
    if code not in LAENDER:
        raise ValueError(
            f"unknown Bundesland code {land!r}; expected one of {', '.join(LAENDER)}"
        )
    rate = _percent(f"kirchensteuer_rate_{code.lower()}", year)
    with localcontext() as ctx:
        ctx.prec = 50
        amount = _dec(base)
        if amount <= 0:
            return 0.0
        return float(rate * amount)
