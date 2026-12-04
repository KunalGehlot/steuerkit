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
    r"\babgeben\b", r"\babgabe\b", r"\b(?:ab|ver)?schicken\b", r"\babsenden\b", r"\beinreichen\b", r"übermitteln",
    r"\bversenden\b", r"(?<!mitteilungen )(?<!benachrichtigungen )\bsenden\b",
    r"erklärung\s+(?:jetzt\s+)?(?:abschließen|übertragen|fertigstellen)\b", r"finanzamt\s+übertragen\b",
    # German: payment and subscriptions ("Zahlungen erhalten?", "Unterhaltszahlungen" and "Zahlen prüfen" stay
    # allowed: only the bare noun "Zahlung" and "Zahlung <verb>" are stops)
    r"\bkaufen\b", r"bezahlen", r"jetzt zahlen", r"zahlungspflichtig", r"kostenpflichtig", r"\bbestellen\b",
    r"\bzur\s+zahlung\b", r"^\W*zahlung\W*$",
    r"\bzahlung\s+(?:abschließen|bestätigen|ausführen|starten|freigeben|autorisieren|durchführen)\b",
    r"zahlungs(?:art|methode)", r"(?:\bund|&)\s+zahlen\W*$",
    r"(?:€|\beur\b|\beuro\b)\s*zahlen\b", r"\bzur\s+kasse\b", r"kauf\s+(?:abschließen|bestätigen)",
    r"abonnieren", r"abonnement", r"abo\b", r"kostenlos\s+testen", r"apple pay", r"paypal", r"kreditkarte",
    r"lastschrift", r"freischalten", r"\b(?:plan|tarif|paket)\s+(?:aus)?wählen\b",
    r"\bwähle\s+(?:deinen|dein|einen|ein)\s+(?:plan|tarif|paket)\b",
    r"\bpremium\s+(?:holen|kaufen|freischalten|testen|abschließen|aktivieren|werden|sichern)\b",
    r"\b(?:auf|zu)\s+premium\b", r"\b(?:face|touch)\s*id\b",
    # German: deletion, logout, legal declarations
    r"löschen", r"\bentfernen\b", r"\babmelden\b", r"ausloggen", r"versichere", r"vollmacht",
    r"bestätige.*(?:richtig|wahrheit|vollständig|korrekt)", r"\bstimme\b.{0,40}\bzu\b", r"akzeptier", r"\bagb\b",
    r"nicht\s+rückgängig",
    # English (Taxfix can run in English; "Payments received" and "severance payment" stay allowed: only the bare
    # noun "Payment" and "<verb> payment" are stops)
    r"\bsubmit\b", r"\bsubmission\b", r"\bsend\b(?!\s+(?:you\s+)?notifications)", r"\bfile\s+now\b",
    r"\bfile\s+(?:my|your|the)\s+(?:tax\s+)?return\b", r"(?:\band|&)\s+file\b", r"^\W*file\W*$",
    r"\bpay\b", r"\bpurchase\b(?!\s+(?:of\s+work|date|price|amount|value))", r"\bbuy\b", r"checkout",
    r"\b(?:continue|proceed|go)\s+to\s+(?:payment|checkout)\b", r"\bpayment\s+(?:method|details|info|information)\b",
    r"^\W*payment\W*$",
    r"\b(?:make|complete|confirm|authori[sz]e|submit|start|finish|process)\s+(?:the\s+|a\s+|your\s+|my\s+)?payment\b",
    r"subscribe", r"\bsubscription", r"\btrial\b", r"\bupgrade\b", r"\bunlock\b",
    r"\b(?:get|try|go)\s+premium\b", r"\b(?:choose|select|pick)\s+(?:a\s+|your\s+|this\s+|the\s+)?plan\b",
    r"\bdelete\b", r"\bremove\b", r"sign ?out", r"sign\s?off", r"log ?out", r"log\s?off",
    r"\baccept\s+(?:the\s+)?(?:terms|conditions)\b", r"\bi\s+(?:hereby\s+)?(?:confirm|declare|certify|agree)\b",
    r"can(?:not|'t|’t|\s+not)\s+be\s+undone",
]

# The element being tapped (or text inside it), or a control (Button, Cell, Link ... by type) under or next to a
# blind tap, that shows a euro amount with cents or "für/for <amount>" is a price button ("Für 39,99 €
# freischalten", "Unlock for €39.99", "Weiter für 39 €") and is refused like a stop term. Plain text showing an
# amount (a refund estimate, a question) is not. Not configurable.
DEFAULT_PRICE_PATTERNS: list[str] = [
    r"\d[,.]\d{2}\s*(?:€|\beur\b|\beuro\b)",
    r"(?:€|\beur\b|\beuro\b)\s*\d+(?:[.,]\d{3})*[,.]\d{2}(?!\d)",
    r"\b(?:für|for)\s+(?:nur\s+|only\s+)?(?:(?:€|\beur\b)\s*\d|\d+(?:[.,]\d+)*\s*(?:€|\beur\b|\beuro\b))",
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
# (case-insensitively) on the value, on a copy without separators (spaces, any dash, underscores, dots, slashes)
# and without a leading "IBAN", and on every number found inside the value (so "StNr 12/345/6789" is caught by
# the anchored Steuernummer pattern too). On top of these, steuerkit.adapters.taxfix.guardrails always refuses
# a value containing an IBAN that passes the ISO 13616 mod-97 check (any country, any separators) and any run of
# 10 or more digits (Steuer-ID, Steuernummer, ELSTER or account number; groups joined by one separator count as
# one run; dates such as 01.02.2025 and amounts such as 1.234,56 do not).
DEFAULT_SENSITIVE_VALUE_PATTERNS: list[str] = [
    r"^[A-Z]{2}\d{2}(?=(?:\s?[A-Z0-9])*?\d(?:\s?\d){5})(?:\s?[A-Z0-9]){11,30}$",  # IBAN (6+ digits in a row)
    r"^\d{2}\s?\d{3}\s?\d{3}\s?\d{3}$",         # Steuer-ID (11 digits)
    r"^\d{2,3}/\d{3,4}/\d{4,5}$",               # Steuernummer
    r"^\d{10,13}$",                              # Steuer-ID, Steuernummer or ELSTER number without separators
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",             # e-mail address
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
