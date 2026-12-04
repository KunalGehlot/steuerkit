"""Offline Driver: synthetic XCUITest screens instead of a phone.

Each screen is XCUITest page-source XML (build it with `el` and `app_xml`), parsed by the same
`parse_page_source` as the real device, so ids, guardrails and the runner behave as on the iPhone.
Every action is recorded; nothing ever touches a device.

    screens = {"q": app_xml(el("StaticText", "Angestellt?", y=150), el("Button", "Ja", y=400)),
               "end": app_xml(el("Button", "Jetzt kostenpflichtig abgeben", y=700))}
    drv = FixtureDriver(screens, start="q", transitions={("q", "Ja"): "end"},
                        alerts={"end": "Jetzt kostenpflichtig abgeben?"})
    drv.tap(drv.snapshot().by_id(2))      # -> screen "end", alert shown
    drv.current, drv.taps                 # ("end", ["Ja"])

Transitions are keyed by (screen name, element text) for taps, (screen, "alert:accept" | "alert:dismiss" |
"alert:<button label>") for alerts and (screen, BACK) for the back swipe; a transition to the screen it starts
from stays there (an answered arrival alert does not come back). Typed text shows up as the field's
value in later snapshots. Taps on disabled elements are recorded but change nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping
from xml.sax.saxutils import quoteattr

from steuerkit.adapters.taxfix.device.screen import Element, Screen, parse_page_source

W, H = 393.0, 852.0  # iPhone 15/16 window in points
BACK = "<back>"


# ---------------------------------------------------------------------- page-source builders
def el(kind: str, label: str = "", value: str = "", x: float = 16, y: float = 0, w: float = 361, h: float = 44,
       enabled: bool = True, children: str = "", name: str | None = None, accessible: bool = True,
       visible: bool = True) -> str:
    """One XCUITest element, e.g. el("Button", "Weiter", y=760). kind without the XCUIElementType prefix."""
    attrs = {
        "type": f"XCUIElementType{kind}", "name": name if name is not None else label, "label": label,
        "value": value, "enabled": str(enabled).lower(), "visible": str(visible).lower(),
        "accessible": str(accessible).lower(), "x": x, "y": y, "width": w, "height": h,
    }
    a = " ".join(f"{k}={quoteattr(str(v))}" for k, v in attrs.items())
    return f"<XCUIElementType{kind} {a}>{children}</XCUIElementType{kind}>"


def app_xml(*children: str, keyboard: bool = False, width: float = W, height: float = H) -> str:
    """A full page source: Application > Window > Other > children (plus a keyboard if asked)."""
    kb = ""
    if keyboard:
        keys = "".join(el("Key", k, x=10 + i * 35, y=height - 152, w=30, h=40) for i, k in enumerate("qwertz"))
        kb = el("Keyboard", "", x=0, y=height - 292, w=width, h=292, accessible=False, children=keys)
    inner = el("Other", "", x=0, y=0, w=width, h=height, accessible=False, children="".join(children))
    window = el("Window", "", x=0, y=0, w=width, h=height, accessible=False, children=inner + kb)
    return '<?xml version="1.0" encoding="UTF-8"?>' + el("Application", "Taxfix", x=0, y=0, w=width, h=height,
                                                          accessible=False, children=window)


# ---------------------------------------------------------------------- driver
@dataclass
class Action:
    """One recorded action."""

    kind: str                 # tap | type | alert | drag | scroll | back | hide_keyboard | activate_app
    screen: str               # screen name when it happened
    target: str = ""          # tapped element text, typed field, alert action, scroll direction
    value: str | None = None  # typed text, alert button label
    points: tuple[float, ...] = ()


class FixtureDriver:
    """A Driver over named synthetic screens. See the module docstring for an example."""

    def __init__(self, screens: Mapping[str, str], start: str,
                 transitions: Mapping[tuple[str, str], str] | None = None,
                 alerts: Mapping[str, str] | None = None, size: tuple[float, float] = (W, H),
                 screenshot: bytes | None = None):
        """screens: name -> page-source XML; start: first screen; transitions: (screen, text) -> next screen;
        alerts: screen -> system alert text shown on arrival until answered; screenshot: bytes for shot=True."""
        self.screens = dict(screens)
        self.transitions = dict(transitions or {})
        self.alerts = dict(alerts or {})
        for name in [start, *(src for src, _ in self.transitions), *self.transitions.values(), *self.alerts]:
            if name not in self.screens:
                raise ValueError(f"unknown screen {name!r}")
        self.size = size
        self.screenshot = screenshot
        self.actions: list[Action] = []
        self.typed: dict[tuple[str, str], str] = {}  # (screen, field) -> text
        self.foreground = True
        self._session: str | None = None
        self._go(start)

    # ------------------------------------------------------------------ state
    def _go(self, name: str) -> None:
        self.current = name
        self._alert = self.alerts.get(name)

    def _follow(self, key: str) -> None:
        nxt = self.transitions.get((self.current, key))
        if nxt and nxt != self.current:  # a transition to the same screen stays there: no new arrival alert
            self._go(nxt)

    @property
    def taps(self) -> list[str]:
        """Texts of the tapped elements, in order ('' for a point with no element)."""
        return [a.target for a in self.actions if a.kind == "tap"]

    @property
    def visited(self) -> list[str]:
        """Screens the recorded actions happened on, without repeats in a row."""
        out: list[str] = []
        for a in self.actions:
            if not out or out[-1] != a.screen:
                out.append(a.screen)
        return out

    @staticmethod
    def field_key(e: Element) -> str:
        """How a typed field is named in `typed` and `actions`: its label, else name, else its position."""
        return e.label or e.name or f"{e.type}@{e.x:.0f},{e.y:.0f}"

    def _parse(self) -> Screen:
        screen = parse_page_source(self.screens[self.current], *self.size)
        for e in screen.all_elements:
            if e.is_input and (self.current, self.field_key(e)) in self.typed:
                e.value = self.typed[(self.current, self.field_key(e))]
        return screen

    # ------------------------------------------------------------------ session
    @property
    def session_id(self) -> str | None:
        return self._session

    def start(self) -> None:
        self._session = "fixture"

    def stop(self, quit: bool = True) -> None:
        self._session = None

    def attach(self, session_id: str, size: tuple[float, float] | None = None) -> bool:
        self._session = session_id
        return True

    def app_in_foreground(self) -> bool:
        return self.foreground

    def activate_app(self) -> None:
        self.foreground = True
        self.actions.append(Action("activate_app", self.current))

    # ------------------------------------------------------------------ reading
    def snapshot(self, shot: bool = True, settle: bool = False) -> Screen:
        screen = self._parse()
        screen.screenshot = self.screenshot if shot else None
        screen.alert_text = self._alert
        return screen

    def alert_text(self) -> str | None:
        return self._alert

    # ------------------------------------------------------------------ acting
    def tap(self, el: Element) -> None:
        self.tap_point(el.cx, el.cy)

    def tap_point(self, x: float, y: float) -> None:
        hits = [e for e in self._parse().elements if e.is_tappable and e.contains(x, y)]
        if not hits:
            self.actions.append(Action("tap", self.current, "", points=(x, y)))
            return
        e = min(hits, key=lambda h: h.w * h.h)  # the innermost control under the finger
        self.actions.append(Action("tap", self.current, e.text, points=(x, y)))
        if e.enabled and not e.is_input:
            self._follow(e.text)

    def type_text(self, el: Element, text: str, clear: bool = True) -> str | None:
        key = (self.current, self.field_key(el))
        self.typed[key] = text if clear else self.typed.get(key, el.value) + text
        self.actions.append(Action("type", self.current, key[1], text))
        return self.typed[key]

    def scroll(self, direction: str) -> None:
        self.actions.append(Action("scroll", self.current, direction))

    def drag(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.actions.append(Action("drag", self.current, points=(x1, y1, x2, y2)))

    def swipe_back(self) -> None:
        self.actions.append(Action("back", self.current))
        self._follow(BACK)

    def hide_keyboard(self) -> None:
        self.actions.append(Action("hide_keyboard", self.current))

    def alert(self, action: str, button_label: str | None = None) -> None:
        """Answer the alert on screen; without one it is only recorded (the real device would raise)."""
        self.actions.append(Action("alert", self.current, action, button_label))
        if self._alert is None:
            return
        self._alert = None
        self._follow(f"alert:{button_label or action}")
