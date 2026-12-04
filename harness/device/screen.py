"""XCUITest page source (XML) -> compact, numbered element list to act on.

Actions name an element by [id] from the last listed screen, and the harness turns that into a tap at
the element's centre; raw coordinates are only needed where the element list is empty.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

TAPPABLE = {
    "Button", "Link", "Cell", "Switch", "Toggle", "SegmentedControl", "TextField", "SecureTextField",
    "TextView", "SearchField", "Picker", "PickerWheel", "DatePicker", "Slider", "Stepper", "MenuItem",
    "CheckBox", "RadioButton", "Tab",
}
INPUTS = {"TextField", "SecureTextField", "TextView", "SearchField"}
LABELLED_CONTAINERS = {"Other", "Image", "Icon", "NavigationBar", "Alert", "Sheet"}
KEYBOARD_TYPES = {"Keyboard"}


@dataclass
class Element:
    idx: int
    type: str
    label: str
    value: str
    enabled: bool
    x: float
    y: float
    w: float
    h: float
    accessible: bool = False
    name: str = ""

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.x + self.w and self.y <= py <= self.y + self.h

    @property
    def is_input(self) -> bool:
        return self.type in INPUTS

    @property
    def is_tappable(self) -> bool:
        return self.type in TAPPABLE or (self.accessible and bool(self.label))

    @property
    def text(self) -> str:
        return self.label or self.value or self.name

    def render(self) -> str:
        label = self.label or (self.name if self.type in TAPPABLE else "") or ""
        if self.type == "StaticText" and not label:
            label = self.value
        s = f"[{self.idx}] {self.type}"
        if label:
            s += f' "{_clip(label, 160)}"'
        if self.type in INPUTS or self.type in {"Switch", "Toggle", "Slider", "PickerWheel", "SegmentedControl",
                                                "CheckBox", "RadioButton"}:
            s += f' value="{_clip(self.value, 80)}"'
        if self.type == "SecureTextField":
            s += " (secure)"
        if not self.enabled:
            s += " (disabled)"
        return s


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s).split()).replace('"', "'")
    return s if len(s) <= n else s[: n - 1] + "…"


@dataclass
class Screen:
    elements: list[Element]
    all_elements: list[Element]
    width: float
    height: float
    keyboard: bool = False
    alert_text: str | None = None
    screenshot: bytes | None = None  # JPEG, already downscaled
    truncated: int = 0

    def by_id(self, idx: int) -> Element | None:
        for e in self.elements:
            if e.idx == idx:
                return e
        return None

    def render(self) -> str:
        head = f"Screen {self.width:.0f}x{self.height:.0f}pt, keyboard {'shown' if self.keyboard else 'hidden'}"
        lines = [head]
        if self.alert_text:
            lines.append(f'SYSTEM ALERT: "{_clip(self.alert_text, 300)}"  (alert accept|dismiss [button]; '
                         "on a payment/submit alert only: alert dismiss Abbrechen)")
        lines += [e.render() for e in self.elements]
        if not self.elements:
            lines.append("(no accessible elements — use the screenshot (shot) and tapxy)")
        if self.truncated:
            lines.append(f"({self.truncated} more text elements not shown; scroll or use the screenshot)")
        return "\n".join(lines)


def _f(a: dict, k: str) -> float:
    try:
        return float(a.get(k, 0) or 0)
    except ValueError:
        return 0.0


def parse_page_source(xml: str, width: float, height: float, max_elements: int = 150) -> Screen:
    root = ET.fromstring(xml)
    all_els: list[Element] = []
    kept: list[Element] = []
    keyboard = False

    def walk(node: ET.Element, in_keyboard: bool) -> None:
        nonlocal keyboard
        tag = node.tag
        if tag.startswith("XCUIElementType"):
            t = tag[len("XCUIElementType"):]
            a = node.attrib
            if t in KEYBOARD_TYPES:
                in_keyboard = True
                keyboard = True
            label = (a.get("label") or "").strip()
            name = (a.get("name") or "").strip()
            value = (a.get("value") or "").strip()
            el = Element(
                idx=-1, type=t, label=label or (name if t not in INPUTS else ""), value=value,
                enabled=a.get("enabled", "true") == "true",
                x=_f(a, "x"), y=_f(a, "y"), w=_f(a, "width"), h=_f(a, "height"),
                accessible=a.get("accessible", "false") == "true", name=name,
            )
            all_els.append(el)
            visible = a.get("visible", "true") == "true"
            on_screen = el.w > 1 and el.h > 1 and el.x < width and el.y < height and el.x + el.w > 0 and el.y + el.h > 0
            if visible and on_screen and not in_keyboard and _keep(el):
                kept.append(el)
        for child in node:
            walk(child, in_keyboard)

    walk(root, False)

    # drop duplicates: same text + same box, or a StaticText that is just the label of a tappable around it
    compact: list[Element] = []
    seen: set[tuple] = set()
    for el in kept:
        key = (el.text, round(el.x), round(el.y), round(el.w), round(el.h))
        if key in seen:
            continue
        if el.type == "StaticText" and any(
            p.is_tappable and p.contains(el.cx, el.cy) and el.text and el.text in p.text for p in compact
        ):
            continue
        seen.add(key)
        compact.append(el)

    compact.sort(key=lambda e: (round(e.y / 4), e.x))
    truncated = 0
    if len(compact) > max_elements:
        tappable = [e for e in compact if e.is_tappable]
        texts = [e for e in compact if not e.is_tappable]
        room = max(0, max_elements - len(tappable))
        truncated = len(texts) - room
        keep_ids = {id(e) for e in tappable} | {id(e) for e in texts[:room]}
        compact = [e for e in compact if id(e) in keep_ids]
    for i, el in enumerate(compact, start=1):
        el.idx = i
    return Screen(elements=compact, all_elements=all_els, width=width, height=height,
                  keyboard=keyboard, truncated=truncated)


def _keep(el: Element) -> bool:
    if el.type in TAPPABLE:
        return el.type != "Image" or bool(el.label)
    if el.type == "StaticText":
        return bool(el.label or el.value)
    if el.type in LABELLED_CONTAINERS:
        return bool(el.label) and (el.accessible or el.type in {"NavigationBar", "Alert", "Sheet"})
    return False
