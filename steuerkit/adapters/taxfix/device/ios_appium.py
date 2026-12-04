"""Real-iPhone driver: Appium XCUITest driver -> WebDriverAgent (built by Xcode) -> Taxfix.

XCUITest can attach to any installed app by bundle id, so Taxfix runs unmodified from the App
Store. noReset=True is essential: without it Appium may wipe the app's data.
"""
from __future__ import annotations

import io
import time
from typing import Any

from steuerkit.config import DeviceConfig
from steuerkit.adapters.taxfix.device.screen import Element, Screen, parse_page_source


def downscale_png_to_jpeg(png: bytes, width: int, quality: int = 70) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(png)) as img:
        img = img.convert("RGB")
        if img.width > width:
            img = img.resize((width, round(img.height * width / img.width)))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()


# Capabilities set here for safety; device.extra_capabilities may not override them.
PROTECTED_CAPABILITIES = {"noreset", "fullreset", "autoacceptalerts", "autodismissalerts", "bundleid", "udid"}


def check_extra_capabilities(extra: dict[str, Any]) -> None:
    """Raise ValueError if extra_capabilities tries to set a safety capability (any vendor prefix, any case)."""
    bad = sorted(k for k in extra if k.rsplit(":", 1)[-1].strip().lower() in PROTECTED_CAPABILITIES)
    if bad:
        raise ValueError(f"device.extra_capabilities may not set {', '.join(bad)}: the driver fixes noReset, "
                         "fullReset, autoAcceptAlerts, autoDismissAlerts, bundleId and udid itself (so Taxfix is "
                         "never wiped and no alert is answered automatically); remove them from config.yaml")


class IOSAppiumDriver:
    RUNNING_IN_FOREGROUND = 4

    def __init__(self, cfg: DeviceConfig):
        self.cfg = cfg
        self.d: Any = None
        self.size: tuple[float, float] = (0.0, 0.0)

    # ------------------------------------------------------------------ session
    def start(self) -> None:
        from appium import webdriver
        from appium.options.ios import XCUITestOptions

        if not self.cfg.udid:
            raise RuntimeError("device.udid is empty — run: xcrun devicectl list devices")
        check_extra_capabilities(self.cfg.extra_capabilities)
        o = XCUITestOptions()
        o.platform_name = "iOS"
        o.automation_name = "XCUITest"
        o.udid = self.cfg.udid
        o.bundle_id = self.cfg.bundle_id
        o.no_reset = True  # never reinstall or clear Taxfix
        o.new_command_timeout = 3600  # sessions are reused across phone.py calls
        if self.cfg.xcode_org_id:
            o.xcode_org_id = self.cfg.xcode_org_id
            o.xcode_signing_id = self.cfg.xcode_signing_id
        if self.cfg.wda_bundle_id:
            o.updated_wda_bundle_id = self.cfg.wda_bundle_id
        o.set_capability("appium:wdaLaunchTimeout", 180_000)
        o.set_capability("appium:autoAcceptAlerts", False)
        o.set_capability("appium:autoDismissAlerts", False)
        for k, v in self.cfg.extra_capabilities.items():
            o.set_capability(k if ":" in k else f"appium:{k}", v)
        o.no_reset = True  # set again last: nothing above may have changed these
        o.set_capability("appium:fullReset", False)
        self.d = webdriver.Remote(self.cfg.appium_url, options=o)
        size = self.d.get_window_size()
        self.size = (float(size["width"]), float(size["height"]))

    @property
    def session_id(self) -> str | None:
        return getattr(self.d, "session_id", None) if self.d is not None else None

    def attach(self, session_id: str, size: tuple[float, float] | None = None) -> bool:
        """Re-use a live Appium session instead of creating one. False if it is gone."""
        from appium import webdriver
        from appium.options.ios import XCUITestOptions

        class _Attached(webdriver.Remote):
            def start_session(self, capabilities, browser_profile=None):  # no NEW_SESSION request
                self.session_id = session_id
                self.caps = {}

        try:
            d = _Attached(self.cfg.appium_url, options=XCUITestOptions())
            raw = d.get_window_size()  # cheap liveness probe
        except Exception:
            return False
        self.d = d
        self.size = size or (float(raw["width"]), float(raw["height"]))
        return True

    def stop(self, quit: bool = True) -> None:
        """quit=False leaves the session running so the next process can attach to it."""
        if not quit:
            self.d = None
            return
        if self.d is not None:
            try:
                self.d.quit()  # ends the WDA session; Taxfix keeps running with your data
            finally:
                self.d = None

    # ------------------------------------------------------------------ reading
    def wait_stable(self, interval: float = 0.25, max_wait: float = 2.0) -> str:
        """Poll the page source until two consecutive reads match (or max_wait); return the last one."""
        deadline = time.monotonic() + max_wait
        prev = self.d.page_source
        while time.monotonic() < deadline:
            time.sleep(interval)
            cur = self.d.page_source
            if cur == prev:
                return cur
            prev = cur
        return prev

    def snapshot(self, shot: bool = True, settle: bool = False) -> Screen:
        xml = self.wait_stable() if settle else self.d.page_source
        screen = parse_page_source(xml, *self.size)
        screen.screenshot = None
        if shot:
            try:
                screen.screenshot = downscale_png_to_jpeg(self.d.get_screenshot_as_png(), self.cfg.screenshot_width)
            except Exception:
                pass
        screen.alert_text = self.alert_text()
        return screen

    def alert_text(self) -> str | None:
        """Text of the system alert on screen plus its buttons, None if there is none."""
        try:
            buttons = self.d.execute_script("mobile: alert", {"action": "getButtons"})
            text = self.d.switch_to.alert.text
            return f"{text}  buttons: {buttons}" if buttons else text
        except Exception:
            return None

    def app_in_foreground(self) -> bool:
        return self.d.query_app_state(self.cfg.bundle_id) == self.RUNNING_IN_FOREGROUND

    def activate_app(self) -> None:
        self.d.activate_app(self.cfg.bundle_id)

    # ------------------------------------------------------------------ acting
    def tap(self, el: Element) -> None:
        self.tap_point(el.cx, el.cy)

    def _xf(self) -> tuple[float, float, float]:
        """(scale, dx, dy) from app points to device-screen points.

        An iPhone-only app on an iPad runs letterboxed and scaled: element frames come in app
        points (window size, e.g. 375x667) while `mobile: tap` / drags use iPad screen points.
        The app frame is found once as the non-black area of a full-resolution screenshot.
        """
        if getattr(self, "_xform", None) is None:
            self._xform = (1.0, 0.0, 0.0)
            try:
                info = self.d.execute_script("mobile: deviceScreenInfo")
                sw, sh = float(info["screenSize"]["width"]), float(info["screenSize"]["height"])
                ww, wh = self.size
                if abs(sw - ww) > 1 or abs(sh - wh) > 1:
                    from PIL import Image
                    img = Image.open(io.BytesIO(self.d.get_screenshot_as_png())).convert("L")
                    W, H = img.size
                    px = W / sw
                    cols = [x for x in range(W) if img.getpixel((x, H // 2)) > 40]
                    x0, x1 = cols[0] / px, (cols[-1] + 1) / px
                    scale = (x1 - x0) / ww  # width only: a raised keyboard would distort the height
                    self._xform = (scale, x0, (sh - wh * scale) / 2)  # app frame is centred vertically
            except Exception:
                pass
        return self._xform

    def _pt(self, x: float, y: float) -> tuple[float, float]:
        s, dx, dy = self._xf()
        return dx + x * s, dy + y * s

    def tap_point(self, x: float, y: float) -> None:
        x, y = self._pt(x, y)
        self.d.execute_script("mobile: tap", {"x": x, "y": y})

    def type_text(self, el: Element, text: str, clear: bool = True) -> str | None:
        self.tap(el)
        time.sleep(0.4)
        try:
            field = self.d.switch_to.active_element
            if clear:
                field.clear()
            field.send_keys(text)
            time.sleep(0.2)
            return field.get_attribute("value")
        except Exception:
            # some custom inputs don't report focus; type into the app instead
            self.d.execute_script("mobile: keys", {"keys": list(text)})
            return None

    def scroll(self, direction: str) -> None:
        swipe = {"down": "up", "up": "down", "left": "right", "right": "left"}[direction]
        self.d.execute_script("mobile: swipe", {"direction": swipe})

    def drag(self, x1: float, y1: float, x2: float, y2: float) -> None:
        x1, y1 = self._pt(x1, y1)
        x2, y2 = self._pt(x2, y2)
        self.d.execute_script("mobile: dragFromToForDuration",
                              {"duration": 0.4, "fromX": x1, "fromY": y1, "toX": x2, "toY": y2})

    def swipe_back(self) -> None:
        w, h = self.size
        x1, y = self._pt(2, h / 2)
        x2, _ = self._pt(w * 0.8, h / 2)
        self.d.execute_script("mobile: dragFromToForDuration",
                              {"duration": 0.3, "fromX": x1, "fromY": y, "toX": x2, "toY": y})

    def hide_keyboard(self) -> None:
        """Press the keyboard key named Fertig, Done or Return (a key press, which in some apps also confirms the
        current field); "Weiter"/"Next" is deliberately not named: it moves on to the next question. If none of
        them can be pressed, Appium's own hideKeyboard is tried, which picks its own way (a key or a tap)."""
        try:
            self.d.execute_script("mobile: hideKeyboard", {"keys": ["Fertig", "Done", "Return"]})
        except Exception:
            try:
                self.d.hide_keyboard()
            except Exception:
                pass

    def alert(self, action: str, button_label: str | None = None) -> None:
        args: dict[str, Any] = {"action": action}
        if button_label:
            args["buttonLabel"] = button_label
        self.d.execute_script("mobile: alert", args)
