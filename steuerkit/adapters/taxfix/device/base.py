"""What the phone runner (steuerkit.adapters.taxfix.phone) and `doctor` need from a device.

IOSAppiumDriver drives the real iPhone; FixtureDriver (steuerkit.adapters.taxfix.device.fixture) serves synthetic screens offline.
All coordinates are in points of the app window, never pixels.
"""
from __future__ import annotations

from typing import Protocol

from steuerkit.adapters.taxfix.device.screen import Element, Screen


class Driver(Protocol):
    size: tuple[float, float]
    """App window size in points (width, height); set by start() or attach()."""

    @property
    def session_id(self) -> str | None:
        """Id of the live automation session, None before start()."""
        ...

    def start(self) -> None:
        """Open a new automation session on the device."""
        ...

    def stop(self, quit: bool = True) -> None:
        """End the session; quit=False only lets go of it so the next process can attach()."""
        ...

    def attach(self, session_id: str, size: tuple[float, float] | None = None) -> bool:
        """Re-use a live session instead of starting one; False if it is gone."""
        ...

    def snapshot(self, shot: bool = True, settle: bool = False) -> Screen:
        """Read the current screen (screenshot only if shot; settle = wait until the page stops changing)."""
        ...

    def tap(self, el: Element) -> None:
        """Tap the centre of an element."""
        ...

    def tap_point(self, x: float, y: float) -> None:
        """Tap a point."""
        ...

    def type_text(self, el: Element, text: str, clear: bool = True) -> str | None:
        """Focus the field, type, and return the field's value afterwards (None if unreadable)."""
        ...

    def scroll(self, direction: str) -> None:
        """direction = where you want to look: 'down' reveals content further down."""
        ...

    def drag(self, x1: float, y1: float, x2: float, y2: float) -> None:
        """Press at (x1, y1) and drag to (x2, y2)."""
        ...

    def swipe_back(self) -> None:
        """Edge swipe from the left: the iOS 'back' gesture."""
        ...

    def hide_keyboard(self) -> None:
        """Close the on-screen keyboard if it is shown, by pressing its Fertig/Done/Return key. In some apps that key
        also confirms (submits) the current field."""
        ...

    def alert(self, action: str, button_label: str | None = None) -> None:
        """Answer the system alert: action 'accept' or 'dismiss', or press the button named button_label."""
        ...

    def alert_text(self) -> str | None:
        """Text (and buttons) of the system alert on screen, None if there is none or it cannot be read."""
        ...

    def app_in_foreground(self) -> bool:
        """Taxfix is the foreground app."""
        ...

    def activate_app(self) -> None:
        """Bring Taxfix to the foreground."""
        ...
