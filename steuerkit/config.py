"""Configuration: one YAML file, every value has a safe default."""
from __future__ import annotations

import difflib
import glob
import re
import typing
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

# Tapping any element whose visible label or value matches one of these (case-insensitive regex, after
# steuerkit.adapters.taxfix.guardrails.normalize_text) is refused. Submission, payment, subscriptions, legal declarations, deletion
# and logout always stay with the human.
DEFAULT_STOP_TERMS: list[str] = [
    # German: submission
    r"\babgeben\b", r"\babgabe\b", r"\babschicken\b", r"\babsenden\b", r"\beinreichen\b", r"übermitteln",
    r"\bversenden\b", r"(?<!mitteilungen )(?<!benachrichtigungen )\bsenden\b",
    # German: payment and subscriptions
    r"\bkaufen\b", r"bezahlen", r"jetzt zahlen", r"zahlungspflichtig", r"kostenpflichtig", r"\bbestellen\b",
    r"\bzur\s+zahlung\b", r"\bzahlung\s+(?:abschließen|bestätigen|ausführen|starten)\b", r"zahlungs(?:art|methode)",
    r"(?:€|\beur\b|\beuro\b)\s*zahlen\b", r"\bzur\s+kasse\b", r"kauf\s+(?:abschließen|bestätigen)",
    r"abonnieren", r"abonnement", r"abo\b", r"kostenlos\s+testen", r"apple pay", r"paypal", r"kreditkarte",
    r"lastschrift",
    # German: deletion, logout, legal declarations
    r"löschen", r"\bentfernen\b", r"\babmelden\b", r"ausloggen", r"versichere", r"vollmacht",
    r"bestätige.*(?:richtig|wahrheit|vollständig|korrekt)", r"\bstimme\b.{0,40}\bzu\b", r"akzeptier", r"\bagb\b",
    # English (Taxfix can run in English)
    r"\bsubmit\b", r"\bsubmission\b", r"\bsend\b(?!\s+(?:you\s+)?notifications)", r"\bfile\s+now\b",
    r"\bfile\s+(?:my|your|the)\s+(?:tax\s+)?return\b",
    r"\bpay\b", r"\bpurchase\b(?!\s+(?:of\s+work|date|price|amount|value))", r"\bbuy\b", r"checkout",
    r"\b(?:continue|proceed|go)\s+to\s+(?:payment|checkout)\b", r"\bpayment\s+method\b",
    r"subscribe", r"\btrial\b", r"\bupgrade\b",
    r"\bdelete\b", r"\bremove\b", r"sign ?out", r"sign\s?off", r"log ?out", r"log\s?off",
    r"\baccept\s+(?:the\s+)?(?:terms|conditions)\b", r"\bi\s+(?:hereby\s+)?(?:confirm|declare|certify|agree)\b",
]

# Typing into a field whose label, name or nearby question matches these goes to the human.
DEFAULT_SENSITIVE_FIELD_TERMS: list[str] = [
    r"\biban\b", r"\bbic\b", r"steuer-?\s?id", r"identifikationsnummer", r"\bidnr\b",
    r"steuernummer", r"passwort", r"kennwort", r"\bpin\b", r"\btan\b",
    r"(bestätigungs|verifizierungs|sicherheits)-?code", r"kartennummer", r"\bcv[cv]\b",
    r"password", r"verification code", r"e-?mail",
    r"\btax\s*id\b", r"tax\s+identification", r"\btax\s+number\b", r"account\s+number", r"bank\s+account",
    r"kontonummer", r"(sozial|renten)?versicherungsnummer", r"social\s+security", r"telefonnummer",
    r"phone\s+number", r"geburtsdatum", r"date\s+of\s+birth",
]

# Values that look like identifiers are treated as sensitive whatever the field is called. Each pattern is tried
# (case-insensitively) on the value and on a copy without spaces, dashes, dots and slashes and without a leading "IBAN".
DEFAULT_SENSITIVE_VALUE_PATTERNS: list[str] = [
    r"^[A-Z]{2}\d{2}(?:\s?[A-Z0-9]){11,30}$",   # IBAN
    r"^\d{2}\s?\d{3}\s?\d{3}\s?\d{3}$",         # Steuer-ID (11 digits)
    r"^\d{2,3}/\d{3,4}/\d{4,5}$",               # Steuernummer
    r"^\d{10,13}$",                              # Steuer-ID, Steuernummer or ELSTER number without separators
    r"@",                                        # e-mail
]

# On an alert about submission/payment/deletion (or one whose text cannot be read) the only button that may be
# pressed is one named explicitly with one of these labels (exact match, case-insensitive, after normalisation).
DEFAULT_CANCEL_TERMS: list[str] = [
    "abbrechen", "cancel", "nein", "no", "zurück", "back", "nicht jetzt", "not now", "später", "later",
    "schließen", "close", "nicht erlauben", "don't allow", "don’t allow",
]


class _Strict(BaseModel):
    """Unknown keys are an error (a typo would otherwise silently fall back to a default)."""

    model_config = ConfigDict(extra="forbid")


class LLMConfig(_Strict):
    # claude_code: run each call through the logged-in `claude` CLI (no API key needed)
    # api: call the Anthropic Messages API directly (needs ANTHROPIC_API_KEY)
    backend: str = "claude_code"
    claude_bin: str = "claude"
    call_timeout: int = 600
    extract_model: str = "claude-opus-5-5"
    advise_model: str = "claude-opus-5-5"
    max_tokens: int = 4096
    max_retries: int = 5
    max_parallel: int = 4  # model calls in flight at once during ingest


class PathsConfig(_Strict):
    # {year} in documents / statements is filled from tax_year (--year overrides it)
    documents: Path = Path("input/{year}/documents")
    statements: Path = Path("input/{year}/statements")
    work: Path = Path("work")  # shared; the ledger is already work/<year>/ledger.json


class DeviceConfig(_Strict):
    appium_url: str = "http://127.0.0.1:4723"
    udid: str = ""
    bundle_id: str = "de.taxfix.Taxfix"
    xcode_org_id: str = ""
    xcode_signing_id: str = "Apple Development"
    wda_bundle_id: str = ""
    screenshot_width: int = 640
    extra_capabilities: dict[str, Any] = Field(default_factory=dict)


class GuardrailConfig(_Strict):
    # extra_*: added to the defaults (use these). stop_terms / sensitive_*: replace the defaults (rarely wanted).
    stop_terms: list[str] = Field(default_factory=lambda: list(DEFAULT_STOP_TERMS))
    sensitive_field_terms: list[str] = Field(default_factory=lambda: list(DEFAULT_SENSITIVE_FIELD_TERMS))
    sensitive_value_patterns: list[str] = Field(
        default_factory=lambda: list(DEFAULT_SENSITIVE_VALUE_PATTERNS)
    )
    extra_stop_terms: list[str] = Field(default_factory=list)
    extra_sensitive_field_terms: list[str] = Field(default_factory=list)
    extra_sensitive_value_patterns: list[str] = Field(default_factory=list)
    cancel_terms: list[str] = Field(default_factory=lambda: list(DEFAULT_CANCEL_TERMS))

    @field_validator("stop_terms", "sensitive_field_terms", "sensitive_value_patterns", "extra_stop_terms",
                     "extra_sensitive_field_terms", "extra_sensitive_value_patterns")
    @classmethod
    def _regexes_compile(cls, v: list[str]) -> list[str]:
        for p in v:
            try:
                re.compile(p)
            except re.error as e:
                raise ValueError(f"not a valid regular expression: {p!r} ({e})") from e
        return v


class UserFact(_Strict):
    """A fact only you know (commute days, home-office days ...). value: null = not answered, skipped."""

    field: str
    value: Any = None
    label: str | None = None
    category: str = "other"
    unit: str | None = None
    note: str | None = None
    year: int | None = None  # set: applies only to that tax year; null: every year


class Config(_Strict):
    tax_year: int = 2025
    llm: LLMConfig = Field(default_factory=LLMConfig)
    paths: PathsConfig = Field(default_factory=PathsConfig)
    device: DeviceConfig = Field(default_factory=DeviceConfig)
    guardrails: GuardrailConfig = Field(default_factory=GuardrailConfig)
    user_facts: list[UserFact] = Field(default_factory=list)
    profile: dict[str, Any] = Field(default_factory=dict)  # prefill for steuerkit.advise.profile.Profile
    base_dir: Path = Path(".")

    def resolve(self, p: Path) -> Path:
        p = Path(p).expanduser()
        return p if p.is_absolute() else (self.base_dir / p)

    def _for_year(self, p: Path) -> Path:
        return self.resolve(Path(str(p).replace("{year}", str(self.tax_year))))

    @property
    def documents_dir(self) -> Path:
        return self._for_year(self.paths.documents)

    @property
    def statements_dir(self) -> Path:
        return self._for_year(self.paths.statements)

    @property
    def all_statements_dirs(self) -> list[Path]:
        """Statement folders of every year. Without {year} in the path that is just statements_dir;
        with it, every existing folder whose {year} part is a 4-digit name."""
        if "{year}" not in str(self.paths.statements):
            return [self.statements_dir]
        pattern = str(self.resolve(self.paths.statements)).replace("{year}", "[0-9][0-9][0-9][0-9]")
        return sorted(Path(m) for m in glob.glob(pattern) if Path(m).is_dir())

    @property
    def work_root(self) -> Path:
        """Shared across years: profile.json, advice.md, extraction cache."""
        return self.resolve(self.paths.work)

    @property
    def work_dir(self) -> Path:
        """Per tax year: ledger.json, review.md."""
        return self.work_root / str(self.tax_year)

    def ledger_path_for(self, year: int) -> Path:
        return self.work_root / str(year) / "ledger.json"

    @property
    def ledger_path(self) -> Path:
        return self.work_dir / "ledger.json"


def load_config(path: str | Path) -> Config:
    """Read config.yaml; a typo or a wrong value exits with a message naming the key."""
    shown = str(path)
    path = Path(path).expanduser().resolve()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        cfg = Config.model_validate(data)
    except ValidationError as e:
        raise SystemExit(config_error(shown, e)) from None
    cfg.base_dir = path.parent
    return cfg


def _model_at(loc: tuple) -> type[BaseModel] | None:
    """The config model at a key path such as ('guardrails',) or ('user_facts', 0); None if not a model."""
    model: type[BaseModel] = Config
    for part in loc:
        if isinstance(part, int):
            continue
        f = model.model_fields.get(str(part))
        if f is None:
            return None
        cands = [f.annotation, *typing.get_args(f.annotation)]
        nxt = next((c for c in cands if isinstance(c, type) and issubclass(c, BaseModel)), None)
        if nxt is None:
            return None
        model = nxt
    return model


def _key_path(loc: tuple) -> str:
    out = ""
    for part in loc:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out


def config_error(name: str, err: ValidationError) -> str:
    """'config.yaml: unknown key guardrail (did you mean guardrails?)', one line per problem."""
    lines = []
    for e in err.errors():
        loc = tuple(e["loc"])
        if e["type"] == "extra_forbidden":
            model = _model_at(loc[:-1])
            close = difflib.get_close_matches(str(loc[-1]), list(model.model_fields) if model else [], n=1)
            hint = f" (did you mean {_key_path(loc[:-1] + (close[0],))}?)" if close else ""
            lines.append(f"{name}: unknown key {_key_path(loc)}{hint}")
        else:
            lines.append(f"{name}: {_key_path(loc) or '(top level)'}: {e['msg']}")
    return "\n".join(lines)
