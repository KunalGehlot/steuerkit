"""Drive Taxfix on the iPhone one command (or one batch) at a time, like a browser user.

    phone.py screen [--shot]            # element list (screenshot only with --shot) -> <state>/last_screen.json
    phone.py shot                       # element list + <state>/screen.jpg
    phone.py tap 7                      # tap element [7] of the last listed screen (re-checked live)
    phone.py tapt "Confirm"             # tap the unique element whose text equals / contains "Confirm"
    phone.py select "Option A" "Option B"   # tapt several options in a row
    phone.py type 4 "663,30"            # tap field [4], replace its text
    phone.py typet "Gross salary" "663,30"  # type into the input nearest below the label "Gross salary"
    phone.py tapxy 196 700              # tap a point (pt), guarded like tap
    phone.py dragxy X1 Y1 X2 Y2         # drag inside a sheet/list; both ends guarded like tapxy
    phone.py scroll down|up
    phone.py back                       # edge swipe back
    phone.py hidekb                     # press the keyboard's Fertig/Done/Return key (may confirm the field)
    phone.py alert accept|dismiss [button label]   # payment/submit or unreadable alert: alert dismiss Abbrechen
    phone.py do "tap 3; type 5 663,30; tapt Weiter; screen"   # batch, one call
    phone.py close                      # end the Appium session (otherwise it is reused by the next call)

Options: -c/--config PATH (default config.yaml in the current directory), --shot.
<state> is the folder `phone` inside paths.work of the config (default work/phone).

Batch: steps are separated by ';' (quote text containing ';'). Only the final screen is printed; a refusal or
error (a driver error included) stops the batch and is printed first. `--shot` / a `shot` step adds the screenshot.

Timing: before every acting step (tap, tapt, select - before each of its taps -, type, typet, tapxy, dragxy,
alert) the runner re-reads the live screen, waiting until the page source is stable (0.25 s polls, max 2 s), and
checks the step against that live screen; there is a short pause (0.3 s) between steps. At the end the screen is
always read again, printed and saved to <state>/last_screen.json; if that read fails the saved screen is deleted.

Ids: [N] in `tap N` / `type N` refers to the screen you last listed (printed by the previous call, or by a
`screen`/`refresh`/`shot` step in this batch). The runner finds that element again on the live screen (same type
and text, frame within 2 pt) and refuses with "the screen changed since [N] was listed; run screen" if it is not
there. `tapt`, `typet` and `select` find their text on the live screen. `select A B` checks every option before
the first tap and re-checks each option before tapping it.

Speed: the Appium session id is kept in <state>/session.json and reused (no new WDA session per call).

Guardrails (steuerkit.adapters.taxfix.guardrails) check every tap, typed value, blind tap, drag and alert against the live screen
before it reaches the phone: submit/pay/subscribe/legal-declaration/delete/logout controls and buttons showing a
euro price are refused, blind taps and drags next to them too, and so are taps on a control without text of its own
(an icon) next to one. Identifiers (Steuer-ID, IBAN, Steuernummer, passwords, codes, e-mail) are never typed, also
inside other text, and neither are control characters (newline, tab, WebDriver key codes). While an alert is open,
taps, typing, blind taps, drags and select are refused: handle it with `alert`. On an alert about
submitting/paying/deleting, or one whose text cannot be read, only an explicit cancel button may be pressed (`alert
dismiss Abbrechen`); a plain accept/dismiss is refused there. scroll and back press no control and are not
checked. hidekb is not checked either: it presses the keyboard's Fertig/Done/Return key, which in some apps also
confirms the current field. Refused steps stay with you.
"""
from __future__ import annotations

import json
import shlex
import sys
import time
from pathlib import Path

from steuerkit.config import Config, load_config
from steuerkit.adapters.taxfix.device.base import Driver
from steuerkit.adapters.taxfix.device.screen import Element, Screen
from steuerkit.adapters.taxfix.guardrails import Guardrails

USAGE = __doc__


class Refused(Exception):
    """A guardrail refused the step."""


class StepError(Exception):
    """The step could not be run (bad id, unknown command, missing argument ...)."""


# ---------------------------------------------------------------------- parsing
def split_batch(text: str) -> list[list[str]]:
    """'tap 3; type 5 "a;b"' -> [['tap','3'], ['type','5','a;b']]. ';' inside quotes is kept."""
    pieces, buf, quote = [], "", ""
    for ch in text:
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == ";":
            pieces.append(buf)
            buf = ""
            continue
        buf += ch
    pieces.append(buf)
    return [shlex.split(p) for p in pieces if p.strip()]


def _norm(s: str) -> str:
    return " ".join((s or "").split()).casefold()


def find_by_text(screen: Screen, text: str) -> Element:
    """Unique element whose visible text equals (else contains) `text`; tappable ones win over static text."""
    want = _norm(text)
    if not want:
        raise StepError("empty text")
    tappable = [e for e in screen.elements if e.is_tappable]
    for pool, test in ((tappable, lambda t: t == want), (screen.elements, lambda t: t == want),
                       (tappable, lambda t: want in t), (screen.elements, lambda t: want in t)):
        hits = [e for e in pool if e.text and test(_norm(e.text))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            shown = ", ".join(f"[{e.idx}] {e.text[:40]!r}" for e in hits[:6])
            raise StepError(f'"{text}" is ambiguous: {shown}; use tap with an id')
    raise StepError(f'no element with text "{text}" on this screen')


def find_input_below(screen: Screen, label: str) -> Element:
    """The input nearest below the element labelled `label` (an input carrying that label itself wins)."""
    want = _norm(label)
    own = [e for e in screen.elements if e.is_input and (want in _norm(e.label) or want in _norm(e.name))]
    if len(own) == 1:
        return own[0]
    anchor = find_by_text(screen, label) if not own else own[0]
    if anchor.is_input:
        return anchor
    below = [e for e in screen.elements if e.is_input and e.y + e.h / 2 > anchor.y + anchor.h / 2]
    if not below:
        raise StepError(f'no input below "{label}"')
    return min(below, key=lambda e: (e.y - anchor.y, abs(e.x - anchor.x)))


# ---------------------------------------------------------------------- last screen
def save_screen(screen: Screen, path: Path) -> None:
    """Write the element list with the real screen size and alert text (for the next call's ids and checks)."""
    data = {"width": screen.width, "height": screen.height, "alert_text": screen.alert_text,
            "elements": [e.__dict__ for e in screen.elements]}
    path.write_text(json.dumps(data, ensure_ascii=False))


def load_screen(path: Path) -> Screen | None:
    """The screen saved by save_screen; None if there is none (or it predates the size being stored)."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        els = [Element(**e) for e in data["elements"]]
        return Screen(elements=els, all_elements=els, width=float(data["width"]), height=float(data["height"]),
                      alert_text=data.get("alert_text"))
    except (ValueError, KeyError, TypeError):
        return None  # unreadable or the old list-only format: read the screen afresh


# ---------------------------------------------------------------------- running
def same_element(a: Element, b: Element, tol: float = 2.0) -> bool:
    """b is a (on another read of the screen): same type and visible text, frame within tol points. A field's
    value is ignored (typing changes it)."""
    return (a.type == b.type and a.label == b.label and (a.is_input or a.value == b.value)
            and all(abs(p - q) <= tol for p, q in ((a.x, b.x), (a.y, b.y), (a.w, b.w), (a.h, b.h))))


def find_same(el: Element, screen: Screen) -> Element | None:
    """The element of `screen` that is `el` (see same_element), None if it is gone or changed."""
    return next((e for e in screen.elements if same_element(el, e)), None)


def alert_open(screen: Screen) -> bool:
    """A system alert is shown (readable or not: an Alert element in the page source counts too)."""
    return screen.alert_text is not None or any(e.type == "Alert" for e in screen.all_elements)


class Runner:
    """Runs phone.py steps against a Driver; every acting step is checked by the Guardrails against a fresh read
    of the live screen first."""

    def __init__(self, drv: Driver, guard: Guardrails, screen: Screen | None = None, pause: float = 0.3,
                 out: Path | None = None):
        """screen: the screen last listed to the user ([N] ids refer to it; never used for checks); out: state
        folder for last_screen.json and screen.jpg (None = keep nothing on disk)."""
        self.drv, self.guard, self.screen, self.pause, self.out = drv, guard, screen, pause, out
        self.live: Screen | None = None  # the latest live read, what the guards checked
        self.want_shot = False
        self.fresh = False  # the listed screen was read after the last action

    # ------------------------------------------------------------------ live screen
    def _live(self, acting: bool = True) -> Screen:
        """Read the live screen (after it settles); refuse if an alert is open and the step is not `alert`."""
        self.fresh = False
        s = self.drv.snapshot(shot=False, settle=True)
        self.live = s
        if acting and alert_open(s):
            raise Refused("an alert is open; handle it with `alert` first")
        return s

    def _listed(self, raw: str) -> Element:
        if self.screen is None:
            raise StepError("No screen listed yet; run: phone.py screen")
        try:
            el = self.screen.by_id(int(raw))
        except ValueError as e:
            raise StepError(f"{raw!r} is not an element id") from e
        if el is None:
            raise StepError(f"No element [{raw}] on the last listed screen; run: phone.py screen")
        return el

    def _by_id(self, raw: str, live: Screen) -> Element:
        """Element [raw] of the listed screen, found again on the live screen."""
        el = find_same(self._listed(raw), live)
        if el is None:
            raise Refused(f"the screen changed since [{raw}] was listed; run screen")
        return el

    # ------------------------------------------------------------------ actions
    def _check_tap(self, el: Element, live: Screen) -> None:
        v = self.guard.check_tap(el, live)
        if not v.ok:
            raise Refused(v.reason)

    def _tap_el(self, el: Element, live: Screen) -> None:
        self._check_tap(el, live)
        self.drv.tap(el)

    def _check_point(self, x: float, y: float, live: Screen) -> None:
        v = self.guard.check_tap_point(x, y, live)
        if not v.ok:
            raise Refused(v.reason)

    def _type_el(self, el: Element, text: str, live: Screen) -> None:
        v = self.guard.check_typed_text(text)
        if not v.ok:
            raise Refused(v.reason)
        self._check_tap(el, live)
        if self.guard.is_sensitive_value(text) or self.guard.is_sensitive_field(el, live):
            raise Refused("sensitive field/value (Steuer-ID, IBAN, password, code) - leave it for the owner to type")
        got = self.drv.type_text(el, text)
        print(f"typed; field now reads: {got!r}")

    def _select(self, options: list[str]) -> None:
        """Tap several options in a row. All are found and checked on the live screen before the first tap; before
        each further tap the screen is read again and that option must still be there, unchanged."""
        if not options:
            raise StepError("select needs at least one option text")
        live = self._live()
        els = [find_by_text(live, t) for t in options]
        for e in els:
            self._check_tap(e, live)
        for i, (text, e) in enumerate(zip(options, els, strict=True)):
            if i:
                time.sleep(self.pause)
                live = self._live()
                cur = find_same(e, live)
                if cur is None:
                    raise Refused(f'the screen changed after the previous tap: "{text}" is gone or moved; run screen')
                e = cur
                self._check_tap(e, live)
            self.drv.tap(e)

    def _alert(self, action: str, label: str | None) -> None:
        if action not in ("accept", "dismiss"):
            raise StepError("alert needs accept or dismiss")
        live = self._live(acting=False)
        v = self.guard.check_alert(action, label, live.alert_text)
        if not v.ok:
            raise Refused(v.reason)
        self.drv.alert(action, label)

    def step(self, argv: list[str]) -> None:
        """Run one command (argv as typed after phone.py)."""
        cmd, a = argv[0], argv[1:]
        try:
            if cmd in ("screen", "refresh"):
                self.refresh()
            elif cmd == "shot":
                self.want_shot = True
                self.refresh()
            elif cmd == "tap":
                self._listed(a[0])
                live = self._live()
                self._tap_el(self._by_id(a[0], live), live)
            elif cmd == "tapt":
                live = self._live()
                self._tap_el(find_by_text(live, " ".join(a)), live)
            elif cmd == "select":
                self._select(a)
            elif cmd == "type":
                self._listed(a[0])
                text = a[1]
                live = self._live()
                self._type_el(self._by_id(a[0], live), text, live)
            elif cmd == "typet":
                label, text = a[0], a[1]
                live = self._live()
                self._type_el(find_input_below(live, label), text, live)
            elif cmd == "tapxy":
                x, y = float(a[0]), float(a[1])
                live = self._live()
                self._check_point(x, y, live)
                self.drv.tap_point(x, y)
            elif cmd == "dragxy":
                x1, y1, x2, y2 = (float(a[i]) for i in range(4))
                live = self._live()
                self._check_point(x1, y1, live)  # a short drag is a press: both ends must be safe to touch
                self._check_point(x2, y2, live)
                self.drv.drag(x1, y1, x2, y2)
            elif cmd in ("scroll", "back", "hidekb"):  # not guarded: no control (hidekb: a keyboard key) is pressed
                self.fresh = False
                if cmd == "scroll":
                    self.drv.scroll(a[0])
                elif cmd == "back":
                    self.drv.swipe_back()
                else:
                    self.drv.hide_keyboard()
            elif cmd == "alert":
                self._alert(a[0], " ".join(a[1:]) or None)
            else:
                raise StepError(f"Unknown command {cmd}")
        except IndexError as e:
            raise StepError(f"{cmd}: missing argument") from e

    def refresh(self) -> Screen:
        """Re-read the screen (after it settles), make it the listed screen and persist it to the state folder."""
        s = self.drv.snapshot(shot=self.want_shot, settle=True)
        self.screen = self.live = s
        self.fresh = True
        if self.out is not None:
            self.out.mkdir(parents=True, exist_ok=True)
            if s.screenshot:
                (self.out / "screen.jpg").write_bytes(s.screenshot)
            save_screen(s, self.out / "last_screen.json")
        return s

    def run(self, steps: list[list[str]]) -> str | None:
        """Run steps; returns the line of the refusal or error that stopped the batch, else None. Every exception
        of a step (driver errors included) stops the batch."""
        for n, argv in enumerate(steps, 1):
            where = f"step {n} ({' '.join(argv)[:60]})"
            try:
                self.step(argv)
            except Refused as e:
                return f"REFUSED at {where}: {e}; remaining steps skipped"
            except StepError as e:
                return f"ERROR at {where}: {e}; remaining steps skipped"
            except Exception as e:  # noqa: BLE001 - a driver error must stop the batch, not crash past finish()
                return f"ERROR at {where}: {type(e).__name__}: {e}; remaining steps skipped"
            if n < len(steps) and argv[0] not in ("screen", "refresh", "shot"):
                time.sleep(self.pause)
        return None

    def finish(self) -> None:
        """Print the final screen (re-read unless the last step already did) and save it as the listed screen."""
        s = self.screen if self.fresh and self.screen is not None else self.refresh()
        print(s.render())
        if s.alert_text:
            print(f"ALERT: {s.alert_text}")
        if s.screenshot and self.out is not None:
            print(f"(screenshot: {self.out / 'screen.jpg'})")


# ---------------------------------------------------------------------- session reuse
def state_dir(cfg: Config) -> Path:
    """Where session.json, last_screen.json and screen.jpg live."""
    return cfg.work_root / "phone"


def _attach_saved(cfg: Config, state: Path, same_device: bool = True) -> Driver | None:
    """The live Appium session saved in state/session.json, None if there is none or it is gone."""
    from steuerkit.adapters.taxfix.device.ios_appium import IOSAppiumDriver

    session = state / "session.json"
    if not session.exists():
        return None
    try:
        info = json.loads(session.read_text())
        if same_device and info.get("udid") != cfg.device.udid:
            return None
        drv = IOSAppiumDriver(cfg.device)
        return drv if drv.attach(info["session_id"], tuple(info["size"])) else None
    except (ValueError, KeyError, TypeError):
        return None


def open_driver(cfg: Config, state: Path) -> Driver:
    """Attach to the Appium session saved in state/session.json, else start one and save it."""
    from steuerkit.adapters.taxfix.device.ios_appium import IOSAppiumDriver

    drv = _attach_saved(cfg, state)
    if drv is not None:
        return drv
    drv = IOSAppiumDriver(cfg.device)
    drv.start()
    state.mkdir(parents=True, exist_ok=True)
    (state / "session.json").write_text(json.dumps({"session_id": drv.session_id, "size": list(drv.size),
                                                    "udid": cfg.device.udid}))
    return drv


def close_session(cfg: Config, state: Path) -> None:
    """End the saved session if it is still alive (never starts a new one just to quit it); forget it either way."""
    drv = _attach_saved(cfg, state, same_device=False)
    try:
        if drv is not None:
            drv.stop()
    finally:
        (state / "session.json").unlink(missing_ok=True)


def _parse_args(argv: list[str]) -> tuple[str, bool, list[str]]:
    """Strip -c/--config PATH and --shot (anywhere); returns (config path, shot, the rest)."""
    config, shot, rest = "config.yaml", False, []
    it = iter(argv)
    for a in it:
        if a == "--shot":
            shot = True
        elif a in ("-c", "--config"):
            config = next(it, "")
        elif a.startswith("--config="):
            config = a.split("=", 1)[1]
        else:
            rest.append(a)
    return config, shot, rest


def _finish(r: Runner, state: Path) -> bool:
    """Print and save the final screen; if it can't be read, delete last_screen.json so no stale id is reused."""
    try:
        r.finish()
        return True
    except Exception as e:  # noqa: BLE001
        (state / "last_screen.json").unlink(missing_ok=True)
        print(f"ERROR reading the screen afterwards ({type(e).__name__}: {e}); the saved screen was removed, "
              "run: phone.py screen")
        return False


def main(argv: list[str]) -> int:
    config, shot, argv = _parse_args(argv)
    if not argv:
        print(USAGE)
        return 1
    path = Path(config).expanduser()
    if not config or not path.exists():
        print(f"{config or '(no path given)'} not found - run: python -m steuerkit init, or pass -c PATH")
        return 1
    cfg = load_config(config)
    state = state_dir(cfg)
    if argv[0] == "close":
        close_session(cfg, state)
        print("session closed")
        return 0
    steps = split_batch(" ".join(argv[1:])) if argv[0] == "do" else [argv]
    guard = Guardrails(cfg.guardrails)
    drv = open_driver(cfg, state)
    r = Runner(drv, guard, load_screen(state / "last_screen.json"), out=state)
    r.want_shot = shot
    ok = False
    try:
        if not drv.app_in_foreground():
            drv.activate_app()
            time.sleep(1.5)
        err = r.run(steps)
        if err:
            print(err)
        ok = err is None
    finally:
        try:
            ok = _finish(r, state) and ok  # always end with a fresh read of the screen
        finally:
            drv.stop(quit=False)  # keep the session for the next call
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
