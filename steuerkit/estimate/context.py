"""Shared state of one estimate run: steps, flags, simplifications and guarded access to `steuerkit.law`.

Every statutory figure is read through :class:`Ctx`. A key without a sourced value for the year raises
``law.NotVerified``; the context turns that into a Steuerberater flag and raises :class:`Skip`, which the
caller catches (``with ctx.guard(...)``) to leave the item out instead of inventing a value.
"""
from __future__ import annotations

from contextlib import contextmanager
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any, Iterator

from steuerkit import law
from steuerkit.law import tariff

from .types import Flag, Step

ZERO = Decimal(0)
ONE = Decimal(1)
CENT = Decimal("0.01")
HUNDRED = Decimal(100)


def D(x: Any) -> Decimal:
    """Exact decimal of a number (floats via their shortest repr)."""
    if isinstance(x, Decimal):
        return x
    if isinstance(x, Fraction):
        return Decimal(x.numerator) / Decimal(x.denominator)
    return Decimal(str(x))


def money(x: Any) -> float:
    """Euros with cents, for output."""
    return float(D(x).quantize(CENT, rounding=ROUND_HALF_UP))


def floor_euro(x: Any) -> int:
    return int(D(x).to_integral_value(rounding=ROUND_FLOOR))


def floor_cent(x: Any) -> Decimal:
    return D(x).quantize(CENT, rounding=ROUND_FLOOR)


def eur(x: Any) -> str:
    """German-style amount for messages (thousands dot, decimal comma, euro sign)."""
    s = f"{D(x).quantize(CENT, rounding=ROUND_HALF_UP):,.2f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".") + " €"


class Skip(Exception):
    """A law value needed for this item is not verified; the item is left out."""

    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


class Ctx:
    def __init__(self, year: int, filing: str):
        self.year = int(year)
        self.filing = filing
        self.steps: list[Step] = []
        self.flags: list[Flag] = []
        self.simplifications: list[str] = []

    # -- law access -------------------------------------------------------------------------------------
    def _missing(self, err: law.NotVerified) -> None:
        self.flag(
            "steuerberater",
            "Value not verified",
            f"`{err.key}` has no sourced value for {err.year}; the item that needs it was left out of "
            "the estimate or rests on an unverified rule. Have this part checked.",
        )

    def has(self, key: str) -> bool:
        return law.has(key, self.year)

    def v(self, key: str) -> Any:
        """The raw sourced value (numbers, booleans or structured data)."""
        try:
            return law.value(key, self.year)
        except law.NotVerified as err:
            self._missing(err)
            raise Skip(key) from None

    def d(self, key: str) -> Decimal:
        return D(self.v(key))

    def pct(self, key: str) -> Decimal:
        """A sourced percentage as a decimal fraction (p -> p / 100)."""
        return self.d(key) / HUNDRED

    def share(self, key: str) -> Fraction:
        """A sourced percentage as the nearest fraction with a denominator up to 100.

        The sourced "zwei Drittel" share is stored as a rounded percentage; this recovers the exact fraction.
        """
        return (Fraction(str(self.v(key))) / 100).limit_denominator(100)

    def param(self, key: str) -> law.Param | None:
        try:
            return law.param(key, self.year)
        except law.NotVerified:
            return None

    def cite(self, *keys: str, extra: str = "") -> str:
        parts: list[str] = []
        for key in keys:
            try:
                text = law.cite(key, self.year)
            except law.NotVerified as err:
                self._missing(err)
                continue
            if text not in parts:
                parts.append(text)
        if extra:
            parts.append(extra)
        return "; ".join(parts)

    def income_tax(self, zve: Any, *, splitting: bool) -> int:
        try:
            return tariff.income_tax(float(D(zve)), self.year, splitting=splitting)
        except law.NotVerified as err:
            self._missing(err)
            raise Skip(err.key) from None

    def soli(self, base: Any, *, joint: bool) -> Decimal:
        try:
            return D(tariff.soli(float(D(base)), self.year, joint=joint))
        except law.NotVerified as err:
            self._missing(err)
            raise Skip(err.key) from None

    def soli_flat(self, base: Any) -> Decimal:
        try:
            return D(tariff.soli_flat(float(D(base)), year=self.year))
        except law.NotVerified as err:
            self._missing(err)
            raise Skip(err.key) from None

    def church_tax(self, base: Any, land: str) -> Decimal:
        try:
            return D(tariff.church_tax(float(D(base)), self.year, land))
        except law.NotVerified as err:
            self._missing(err)
            raise Skip(err.key) from None

    def top_zone_from(self) -> Decimal | None:
        try:
            return D(tariff.top_zone_from(self.year))
        except law.NotVerified:
            return None

    @contextmanager
    def guard(self) -> Iterator[None]:
        """Run an item; if a law value is missing, the item is skipped (the flag is already recorded)."""
        try:
            yield
        except Skip:
            pass

    # -- recording --------------------------------------------------------------------------------------
    def step(self, label: str, amount: Any, *keys: str, basis: str | None = None,
             person: str | None = None) -> None:
        if basis is None:
            basis = self.cite(*keys)
        self.steps.append(Step(label=label, amount=money(amount), basis=basis, keys=tuple(keys), person=person))

    def flag(self, level: str, topic: str, message: str, basis: str = "") -> None:
        if any(f.level == level and f.topic == topic and f.message == message for f in self.flags):
            return
        self.flags.append(Flag(level=level, topic=topic, message=message, basis=basis))  # type: ignore[arg-type]

    def simplify(self, text: str) -> None:
        if text not in self.simplifications:
            self.simplifications.append(text)
