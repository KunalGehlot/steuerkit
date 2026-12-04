"""Driver + SDK wiring, without a phone or network."""
import io
import json

import pytest

try:  # newer anthropic SDKs ship their HTTP layer as httpx2
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx
from fakes import app_xml, el

from steuerkit.config import DeviceConfig, LLMConfig
from steuerkit.adapters.taxfix.device.ios_appium import IOSAppiumDriver
from steuerkit.llm import LLM


def png(w=1179, h=2556) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, format="PNG")
    return buf.getvalue()


class FakeWD:
    def __init__(self):
        self.scripts = []
        self.page_source = app_xml(el("StaticText", "Frage", y=150), el("Button", "Weiter", x=16, y=760, w=361, h=50))

    def get_window_size(self):
        return {"width": 393, "height": 852}

    def get_screenshot_as_png(self):
        return png()

    def execute_script(self, name, args=None):
        self.scripts.append((name, args))
        if name == "mobile: alert":
            raise RuntimeError("no alert")
        return None

    def query_app_state(self, bundle):
        return 4

    def quit(self):
        self.scripts.append(("quit", None))


def test_start_sets_safe_capabilities(monkeypatch):
    captured = {}

    def fake_remote(url, options):
        captured["url"], captured["caps"] = url, options.to_capabilities()
        return FakeWD()

    import appium.webdriver
    monkeypatch.setattr(appium.webdriver, "Remote", fake_remote)
    cfg = DeviceConfig(udid="00008130-ABC", xcode_org_id="TEAM123", wda_bundle_id="com.example.WDA")
    d = IOSAppiumDriver(cfg)
    d.start()
    caps = captured["caps"]
    assert caps["platformName"].lower() == "ios"
    assert caps["appium:automationName"] == "XCUITest"
    assert caps["appium:noReset"] is True          # never wipe Taxfix
    assert caps["appium:bundleId"] == "de.taxfix.Taxfix"
    assert caps["appium:udid"] == "00008130-ABC"
    assert caps["appium:xcodeOrgId"] == "TEAM123"
    assert caps["appium:updatedWDABundleId"] == "com.example.WDA"
    assert caps["appium:autoAcceptAlerts"] is False
    assert d.size == (393.0, 852.0)


def test_extra_capabilities_cannot_override_safety_capabilities(monkeypatch):
    import appium.webdriver
    monkeypatch.setattr(appium.webdriver, "Remote", lambda url, options: FakeWD())
    for key in ("noReset", "appium:noReset", "APPIUM:NORESET", "fullReset", "appium:fullReset", "autoAcceptAlerts",
                "appium:autoDismissAlerts", "bundleId", "appium:bundleid", "udid", "appium:udid"):
        d = IOSAppiumDriver(DeviceConfig(udid="x", extra_capabilities={key: True}))
        with pytest.raises(ValueError, match="may not set"):
            d.start()
        assert d.d is None, key                                    # no session was opened
    captured = {}

    def fake_remote(url, options):
        captured["caps"] = options.to_capabilities()
        return FakeWD()

    monkeypatch.setattr(appium.webdriver, "Remote", fake_remote)
    IOSAppiumDriver(DeviceConfig(udid="x", extra_capabilities={"showXcodeLog": True})).start()
    assert captured["caps"]["appium:showXcodeLog"] is True and captured["caps"]["appium:noReset"] is True


def test_snapshot_and_actions_use_points_not_pixels():
    d = IOSAppiumDriver(DeviceConfig(udid="x", screenshot_width=640))
    d.d, d.size = FakeWD(), (393.0, 852.0)
    s = d.snapshot()
    assert [e.text for e in s.elements] == ["Frage", "Weiter"]
    from PIL import Image
    assert Image.open(io.BytesIO(s.screenshot)).width == 640  # downscaled JPEG for the model
    d.tap(s.by_id(2))
    assert d.d.scripts[-1] == ("mobile: tap", {"x": 196.5, "y": 785.0})  # centre of the button in points
    d.scroll("down")
    assert d.d.scripts[-1] == ("mobile: swipe", {"direction": "up"})  # swipe up to see content below
    assert d.app_in_foreground()


def _mock_client(response_body: dict, seen: list):
    import anthropic

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=response_body)

    return anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def _msg(content):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": content, "stop_reason": "tool_use", "stop_sequence": None,
            "usage": {"input_tokens": 1200, "output_tokens": 80, "cache_read_input_tokens": 1000,
                      "cache_creation_input_tokens": 0}}


def test_structured_call_forces_the_tool_and_returns_its_input():
    seen = []
    client = _mock_client(_msg([{"type": "tool_use", "id": "t1", "name": "record_candidates",
                                 "input": {"candidates": []}}]), seen)
    llm = LLM(LLMConfig(), client=client)
    out = llm.structured(system="s", content=[{"type": "text", "text": "x"}], tool_name="record_candidates",
                         description="d", schema={"type": "object", "properties": {}})
    assert out == {"candidates": []}
    req = seen[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["tool_choice"] == {"type": "tool", "name": "record_candidates"}
    assert llm.usage.cache_read_tokens == 1000
