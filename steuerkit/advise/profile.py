"""Your situation across years: arrival, degrees, jobs, earlier returns.

Everything that depends on dates (residency per year, study years, filing deadlines) is computed
here in code, not by the model.
"""
from __future__ import annotations

import difflib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from steuerkit.config import Config
from steuerkit.numbers import parse_date


def parse_month(s: str | None, *, end: bool = False) -> date | None:
    """'2023-10' -> 2023-10-01 (or the month's last day with end=True); full ISO dates pass through."""
    if not s:
        return None
    s = str(s).strip()
    d = parse_date(s)
    if d:
        return d
    try:
        y, m = (int(x) for x in s.replace("/", "-").split("-")[:2])
    except ValueError:
        try:
            y, m = int(s), (12 if end else 1)
        except ValueError:
            return None
    if not end:
        return date(y, m, 1)
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


def _as_text(v: Any) -> Any:
    """YAML turns an unquoted 2019-10-01 into a date and 2019 into an int; the profile stores text."""
    if isinstance(v, date):  # datetime is a date too
        return v.isoformat()
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    return v


class Degree(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = ""
    institution: str = ""
    country: str = ""
    start: str | None = None  # YYYY-MM
    end: str | None = None  # YYYY-MM (completion / expected end)
    completed: bool | None = None
    full_time: bool | None = None

    _text = field_validator("start", "end", mode="before")(_as_text)

    def overlaps(self, year: int) -> bool:
        s = parse_month(self.start)
        e = parse_month(self.end, end=True) if self.end else None
        if s is None:
            return False
        return s.year <= year and (e is None or e.year >= year)


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employer: str = ""
    type: str = ""  # fulltime | werkstudent | minijob | internship | freelance | abroad
    country: str = "DE"
    start: str | None = None
    end: str | None = None

    _text = field_validator("start", "end", mode="before")(_as_text)

    def overlaps(self, year: int) -> bool:
        s = parse_month(self.start)
        e = parse_month(self.end, end=True) if self.end else None
        return s is not None and s.year <= year and (e is None or e.year >= year)

    def short(self) -> str:
        return f"{self.employer} ({self.type or 'job'}, {self.country}, {self.start or '?'}–{self.end or 'now'})"


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arrived_in_germany: str | None = None  # date of first Anmeldung
    home_country: str | None = None
    first_degree: Degree | None = None
    german_study: Degree | None = None
    jobs: list[Job] = Field(default_factory=list)
    jobs_complete: bool = False
    prior_returns: dict[str, str] = Field(default_factory=dict)  # "2023": none | filed | assessed
    flags: dict[str, Any] = Field(default_factory=dict)
    answers: list[dict] = Field(default_factory=list)  # every advisor Q&A, for dedupe and context

    _text = field_validator("arrived_in_germany", mode="before")(_as_text)

    @field_validator("prior_returns", mode="before")
    @classmethod
    def _year_keys(cls, v: Any) -> Any:
        return {str(k): val for k, val in v.items()} if isinstance(v, dict) else v

    # ------------------------------------------------------------------ dates
    @property
    def arrival(self) -> date | None:
        return parse_date(self.arrived_in_germany) if self.arrived_in_germany else None

    def residency(self, year: int) -> str:
        a = self.arrival
        if a is None:
            return "unknown"
        if a.year > year:
            return "no"
        if a.year == year and (a.month, a.day) != (1, 1):
            return f"partial (from {a.isoformat()})"
        return "full"

    def studying(self, year: int) -> bool:
        return bool(self.german_study and self.german_study.overlaps(year))

    def second_degree(self) -> bool | None:
        """True if the German study started after a completed first degree."""
        if not self.german_study or not self.first_degree:
            return None
        if self.first_degree.completed is False:
            return False
        fe, gs = parse_month(self.first_degree.end, end=True), parse_month(self.german_study.start)
        if self.first_degree.completed and (fe is None or gs is None or fe <= gs):
            return True
        return None

    def jobs_in(self, year: int) -> list[Job]:
        return [j for j in self.jobs if j.overlaps(year)]

    def scope_years(self, tax_year: int, today: date) -> list[int]:
        last = min(tax_year, today.year - 1)  # a year can be filed once it is over
        first = last - 3
        if self.arrival:
            first = max(self.arrival.year, today.year - 7)  # oldest year whose loss window is still open
        return list(range(first, last + 1))

    # ------------------------------------------------------------------ text
    def context_for_year(self, year: int) -> str:
        parts = [f"residency in Germany: {self.residency(year)}"]
        if self.studying(year) and self.german_study:
            kind = {True: "second degree (after a completed first degree): study costs are Werbungskosten",
                    False: "first degree: study costs are only Sonderausgaben",
                    None: "unclear whether first or second degree"}[self.second_degree()]
            parts.append(f"studying {self.german_study.name} at {self.german_study.institution} — {kind}")
        jobs = self.jobs_in(year)
        if jobs:
            parts.append("jobs: " + "; ".join(j.short() for j in jobs))
        if self.flags.get("blocked_account_provider"):
            parts.append(f"blocked account with {self.flags['blocked_account_provider']} (payouts are own money)")
        if self.flags.get("supports_relatives"):
            parts.append("sends support to relatives abroad")
        if self.flags.get("foreign_accounts"):
            parts.append("has bank accounts/investments abroad")
        return "; ".join(parts)

    def render(self) -> str:
        lines = [f"Arrived in Germany: {self.arrived_in_germany or 'unknown'}; home country: {self.home_country or '?'}"]
        for label, d in (("First degree", self.first_degree), ("German study", self.german_study)):
            if d:
                lines.append(f"{label}: {d.name} — {d.institution} ({d.country}), {d.start or '?'}–{d.end or '?'}, "
                             f"completed={d.completed}, full_time={d.full_time}")
        lines.append(f"Second degree (study costs = Werbungskosten): {self.second_degree()}")
        lines.append("Jobs: " + ("; ".join(j.short() for j in self.jobs) or "none recorded"))
        lines.append("Earlier German returns: " + (", ".join(f"{y}: {s}" for y, s in sorted(self.prior_returns.items()))
                                                   or "unknown"))
        if self.flags:
            lines.append("Flags: " + ", ".join(f"{k}={v}" for k, v in self.flags.items()))
        return "\n".join(lines)


# ---------------------------------------------------------------------- deadlines
@dataclass
class YearRow:
    year: int
    residency: str
    studying: bool
    jobs: str
    prior: str
    voluntary_deadline: date
    loss_deadline: date
    voluntary_open: bool
    loss_open: bool
    urgent: bool
    note: str


def year_rows(profile: Profile, years: list[int], today: date) -> list[YearRow]:
    rows = []
    for y in years:
        vol, loss = date(y + 4, 12, 31), date(y + 7, 12, 31)  # §169 AO 4 years; loss: +3 years Anlaufhemmung
        prior = profile.prior_returns.get(str(y), "?")
        res = profile.residency(y)
        if res == "no":
            note = "not resident in Germany: no German return unless you had German income"
        elif prior == "assessed":
            note = "a Steuerbescheid exists: new costs/losses only via Einspruch (1 month) or a correction rule"
        elif today <= vol:
            note = f"return possible until {vol:%d.%m.%Y}"
        elif today <= loss:
            note = (f"refund window closed {vol:%d.%m.%Y}; a loss determination (Verlustfeststellung) is still "
                    f"possible until {loss:%d.%m.%Y} if no Bescheid exists")
        else:
            note = "too late"
        open_deadline = vol if today <= vol else loss
        urgent = res != "no" and prior != "assessed" and 0 <= (open_deadline - today).days <= 60
        rows.append(YearRow(
            year=y, residency=res, studying=profile.studying(y),
            jobs="; ".join(j.short() for j in profile.jobs_in(y)) or "—",
            prior=prior, voluntary_deadline=vol, loss_deadline=loss,
            voluntary_open=today <= vol, loss_open=today <= loss, urgent=urgent, note=note))
    return rows


def render_year_rows(rows: list[YearRow]) -> str:
    out = ["| Year | Resident | Studying | Jobs | Earlier return | Deadline note |", "|---|---|---|---|---|---|"]
    for r in rows:
        flag = " **URGENT**" if r.urgent else ""
        out.append(f"| {r.year} | {r.residency} | {'yes' if r.studying else 'no'} | {r.jobs} | {r.prior} | "
                   f"{r.note}{flag} |")
    return "\n".join(out)


# ---------------------------------------------------------------------- storage
def profile_path(cfg: Config) -> Path:
    return cfg.work_root / "profile.json"


_NESTED: dict[str, type[BaseModel]] = {"first_degree": Degree, "german_study": Degree, "jobs": Job}


def _known(loc: tuple) -> list[str]:
    """The keys allowed where the last part of `loc` sits: the profile's own, or a degree's or a job's."""
    model = _NESTED.get(str(loc[0])) if len(loc) > 1 else Profile
    return list(model.model_fields) if model else []


def _unknown(source: str, prefix: str, loc: tuple) -> str:
    known = _known(loc)
    near = difflib.get_close_matches(str(loc[-1]), known, n=1)
    hint = f" (did you mean {near[0]}?)" if near else f" (allowed: {', '.join(known)})"
    return f"{source}: unknown key {prefix}{'.'.join(str(x) for x in loc)}{hint}"


def profile_error(source: str, e: ValidationError, prefix: str = "") -> str:
    """One line per bad key, naming the file and the key; unknown keys get a 'did you mean'."""
    lines = []
    for err in e.errors():
        if err["type"] == "extra_forbidden" and _known(err["loc"]):
            lines.append(_unknown(source, prefix, err["loc"]))
        else:
            lines.append(f"{source}: {prefix}{'.'.join(str(x) for x in err['loc'])}: {err['msg']}")
    return "\n".join(lines)


def _unknown_keys(profile: dict, source: str, prefix: str) -> str:
    """Unknown key names in a profile mapping, checked before empty values are dropped (an empty misspelt key would
    otherwise vanish without a word)."""
    locs: list[tuple] = []
    for k, v in profile.items():
        if k not in Profile.model_fields:
            locs.append((k,))
        elif k in ("first_degree", "german_study") and isinstance(v, dict):
            locs += [(k, sub) for sub in v if sub not in Degree.model_fields]
        elif k == "jobs" and isinstance(v, list):
            locs += [(k, i, sub) for i, job in enumerate(v) if isinstance(job, dict)
                     for sub in job if sub not in Job.model_fields]
    return "\n".join(_unknown(source, prefix, loc) for loc in locs)


def load_profile(cfg: Config) -> Profile:
    p = profile_path(cfg)
    try:
        prof = Profile.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else Profile()
    except ValidationError as e:
        raise SystemExit(profile_error(str(p), e)) from None
    if cfg.profile:  # values written in config.yaml win over stored ones
        bad = _unknown_keys(cfg.profile, "config.yaml", "profile.")
        if bad:
            raise SystemExit(bad)
        merged = prof.model_dump()
        for k, v in cfg.profile.items():
            if v not in (None, "", [], {}):
                merged[k] = v
        if cfg.profile.get("jobs"):
            merged["jobs_complete"] = True
        try:
            prof = Profile.model_validate(merged)
        except ValidationError as e:
            raise SystemExit(profile_error("config.yaml", e, "profile.")) from None
    return prof


def save_profile(cfg: Config, prof: Profile) -> None:
    p = profile_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(prof.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------- intake
def _yes(s: str) -> bool | None:
    s = s.strip().lower()
    if s in ("y", "yes", "j", "ja", "true", "1"):
        return True
    if s in ("n", "no", "nein", "false", "0"):
        return False
    return None


def run_intake(prof: Profile, years: Callable[[], list[int]], *, inp: Callable[[str], str] = input,
               out: Callable[[str], None] = print, save: Callable[[], None] = lambda: None) -> Profile:
    """Ask only what's missing. Blank answers skip; you can re-run any time."""

    def ask(prompt: str) -> str:
        return inp(f"  {prompt}\n  > ").strip()

    def ask_yes(prompt: str) -> bool | None:
        while True:
            raw = ask(prompt + " [y/n, blank = skip]")
            if not raw:
                return None
            v = _yes(raw)
            if v is not None:
                return v
            out("  please answer y or n")

    asked = False
    if not prof.arrived_in_germany:
        out("\nA few facts decide which years and rules apply. Blank = skip.")
        asked = True
        raw = ask("When did you first register an address in Germany (Anmeldung)? YYYY-MM-DD")
        d = parse_date(raw) if raw else None
        if d:
            prof.arrived_in_germany = d.isoformat()
    if not prof.home_country:
        raw = ask("Which country did you move from?")
        if raw:
            prof.home_country = raw
    if prof.first_degree is None:
        raw = ask("Your first completed degree before studying in Germany — 'name; country; completion YYYY-MM' "
                  "(e.g. 'BSc Physics; Spain; 2017-07')")
        if raw:
            parts = [p.strip() for p in raw.split(";")] + ["", "", ""]
            prof.first_degree = Degree(name=parts[0], country=parts[1], end=parts[2] or None)
            prof.first_degree.completed = ask_yes("Did you receive the final degree certificate before your "
                                                  "German study started?")
    if prof.german_study is None:
        raw = ask("Your study in Germany — 'program; university; start YYYY-MM; end YYYY-MM' "
                  "(blank if you didn't study here)")
        if raw:
            parts = [p.strip() for p in raw.split(";")] + ["", "", "", ""]
            prof.german_study = Degree(name=parts[0], institution=parts[1], country="Germany",
                                       start=parts[2] or None, end=parts[3] or None)
            prof.german_study.full_time = ask_yes("Was it full-time?")
    save()
    if not prof.jobs_complete:
        out("  Jobs (Germany and abroad) since the year you arrived, one per line:\n"
            "  'employer; type (fulltime/werkstudent/minijob/internship/freelance); country; start YYYY-MM; end YYYY-MM'\n"
            "  Blank line to finish.")
        while True:
            raw = inp("  job> ").strip()
            if not raw:
                break
            parts = [p.strip() for p in raw.split(";")] + ["", "", "", "", ""]
            prof.jobs.append(Job(employer=parts[0], type=parts[1].lower(), country=parts[2] or "DE",
                                 start=parts[3] or None, end=parts[4] or None))
        prof.jobs_complete = True
        save()
    for y in years():
        if str(y) not in prof.prior_returns and prof.residency(y) != "no":
            raw = ask(f"{y}: did you already file a German tax return? [none / filed / assessed (Bescheid received)]")
            v = raw.lower()
            if v in ("none", "filed", "assessed"):
                prof.prior_returns[str(y)] = v
            elif v in ("n", "no"):
                prof.prior_returns[str(y)] = "none"
    flags = [
        ("foreign_income_arrival_year", "In the year you arrived, did you earn income abroad before moving?"),
        ("foreign_accounts", "Since arriving, have you had bank accounts, fixed deposits or investments abroad?"),
        ("supports_relatives", "Do you send money to support parents or other relatives abroad?"),
        ("scholarship", "Did you receive a scholarship or stipend in Germany?"),
        ("unemployment_benefit", "Did you receive Arbeitslosengeld or other benefits from the Agentur für Arbeit?"),
        ("study_loan", "Was your study financed by a loan (e.g. an education loan from home)?"),
        ("moved_for_job", "Did you move flat/city for a job after your studies?"),
    ]
    for key, prompt in flags:
        if key not in prof.flags:
            prof.flags[key] = ask_yes(prompt)  # None = skipped; not asked again (edit profile.json to change)
    if "blocked_account_provider" not in prof.flags:
        raw = ask("Blocked account (Sperrkonto) provider, e.g. Fintiba / Expatrio / Coracle (blank if none)")
        prof.flags["blocked_account_provider"] = raw or None
    save()
    if asked:
        out("  Saved. Edit work/profile.json or config.yaml → profile: to correct anything.")
    return prof
