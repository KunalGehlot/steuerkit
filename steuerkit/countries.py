"""Home-country presets: what a German return needs to know about the country someone came from.

The statement detectors and prompts are generic. A preset adds what only makes sense for one
country: its banks and remittance channels as they show up in German statement text, its
airlines/travel portals, investment platforms and education lenders, how its bank exports reveal
their currency and how a header spells it (aliases such as Rs), and a few facts for the analysis (the country group for support payments, the
name of its withholding tax).

The preset is chosen from ``profile.home_country`` (``preset_for``). Without one, only the generic
patterns apply. Statement currency detection is different: a bank's currency is a property of the
file, not of the person, so ingest uses every preset's ``bank_currency_patterns``.

Adding a country: append a ``CountryPreset`` to ``PRESETS``. Patterns are case-insensitive regex
fragments (leave a field empty if unsure). Only put facts in ``support_country_group``,
``withholding_name`` and ``notes`` that you have checked against a source — the BMF
Ländergruppeneinteilung for the group, the double-tax treaty for withholding — because the
advisor presents them as facts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CountryPreset:
    code: str  # ISO 3166-1 alpha-2
    names: tuple[str, ...]  # lowercase names/aliases matched against profile.home_country
    currency: str  # ISO 4217
    bank_patterns: str = ""  # banks / remittance channels in German statement text (transfers in/out)
    bank_currency_patterns: str = ""  # identifies a statement file from a bank in that country
    airline_patterns: str = ""  # home-country airlines and travel portals
    broker_patterns: str = ""  # home-country investment platforms
    lender_patterns: str = ""  # home-country education lenders
    university_patterns: str = ""  # home-country-specific university/admission payees (e.g. APS)
    currency_aliases: tuple[str, ...] = ()  # non-ISO spellings of the currency in statement headers (e.g. Rs)
    capital_income_examples: str = ""  # prompt text: typical foreign capital income
    withholding_name: str = ""  # name of the home country's withholding tax on capital income
    support_country_group: int | None = None  # BMF Ländergruppe of the country (1-4)
    notes: tuple[str, ...] = ()  # further checked facts for the analysis context

    def facts(self) -> str:
        """The preset's facts as context lines for the analysis."""
        lines = [f"Home-country preset: {self.names[0].title() if self.names else self.code} ({self.code}), "
                 f"currency {self.currency}"]
        if self.support_country_group is not None:
            lines.append(f"- BMF Ländergruppe for support payments (FOREIGN_SUPPORT): group "
                         f"{self.support_country_group}")
        if self.capital_income_examples:
            lines.append(f"- Typical capital income there (FOREIGN_CAPITAL): {self.capital_income_examples}")
        if self.withholding_name:
            lines.append(f"- Withholding tax there: {self.withholding_name} (credited up to the treaty rate)")
        lines += [f"- {n}" for n in self.notes]
        return "\n".join(lines)


PRESETS: tuple[CountryPreset, ...] = (
    CountryPreset(
        code="IN",
        names=("india", "bharat", "republic of india"),
        currency="INR",
        bank_patterns=r"\binr\b|\b(sbi|hdfc|icici|axis bank|kotak|state bank of india|canara)\b",
        bank_currency_patterns=(r"(?<![a-z])(icici|sbi|hdfc|kotak|axis bank|idfc|yes bank|bank of baroda|"
                                r"punjab national|canara|ifsc|inr)(?![a-z])|state bank of india|₹"),
        airline_patterns=r"air india|vistara|\bindigo\b|makemytrip|cleartrip|yatra",
        broker_patterns=r"zerodha|groww|upstox|vested|indmoney",
        lender_patterns=r"avanse|credila|auxilo|\bemi\b",
        # APS (Akademische Prüfstelle) vets applicants from India and a few other countries
        university_patterns=r"\baps\b",
        currency_aliases=("rs", "rs."),
        capital_income_examples="fixed deposits (FD), NRE/NRO accounts",
        withholding_name="TDS",
        support_country_group=4,
        notes=("Interest that is tax-free in India (e.g. NRE accounts) is still taxable in Germany.",
               "Treaty: DBA Deutschland–Indien."),
    ),
)


def _key(s: str) -> str:
    return " ".join(s.casefold().replace(".", " ").split())


def preset_for(home_country: str | None) -> CountryPreset | None:
    """The preset whose ISO code or one of whose names equals home_country (case-insensitive); else None."""
    if not home_country or not (k := _key(home_country)):
        return None
    for p in PRESETS:
        if k == p.code.casefold() or k in {_key(n) for n in p.names}:
            return p
    return None


def currency_alias_map() -> dict[str, str]:
    """Lowercase alias -> ISO code over all presets. An alias that two presets claim for different
    currencies (Rs is also PKR, LKR, NPR) is dropped: it is unknown, not a guess."""
    seen: dict[str, str | None] = {}
    for p in PRESETS:
        for a in p.currency_aliases:
            a = a.casefold()
            seen[a] = p.currency if seen.get(a, p.currency) == p.currency else None
    return {a: c for a, c in seen.items() if c}


def bank_currency_rules() -> list[tuple[re.Pattern[str], str]]:
    """(regex, currency) for every preset: which bank a statement file comes from tells its currency."""
    return [(re.compile(p.bank_currency_patterns, re.IGNORECASE), p.currency)
            for p in PRESETS if p.bank_currency_patterns]
