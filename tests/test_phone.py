import json
import subprocess
import sys
from pathlib import Path

import pytest
from fakes import H, W, app_xml, el

from steuerkit.adapters.taxfix import phone
from steuerkit.config import DeviceConfig, GuardrailConfig
from steuerkit.adapters.taxfix.device.base import Driver
from steuerkit.adapters.taxfix.device.fixture import FixtureDriver
from steuerkit.adapters.taxfix.device.ios_appium import IOSAppiumDriver
from steuerkit.adapters.taxfix.device.screen import parse_page_source
from steuerkit.adapters.taxfix.guardrails import Guardrails

ROOT = Path(__file__).resolve().parent.parent


class FakeDriver:
    def __init__(self, xml, size=(W, H), alert=None):
        self.xml, self.size, self.alert_shown, self.calls = xml, size, alert, []

    def snapshot(self, shot=True, settle=False):
        self.calls.append(("snapshot", shot, settle))
        s = parse_page_source(self.xml, *self.size)
        s.alert_text = self.alert_shown
        return s

    def tap(self, e):
        self.calls.append(("tap", e.text))

    def tap_point(self, x, y):
        self.calls.append(("tapxy", x, y))

    def drag(self, x1, y1, x2, y2):
        self.calls.append(("drag", x1, y1, x2, y2))

    def type_text(self, e, text):
        self.calls.append(("type", e.idx, text))
        return text

    def alert_text(self):
        return self.alert_shown

    def alert(self, a, label):
        self.calls.append(("alert", a, label))


XML = app_xml(
    el("StaticText", "Gross salary", y=100, h=20),
    el("TextField", "", y=124, name="answer::submit"),
    el("StaticText", "Steuer-ID", y=200, h=20),
    el("TextField", "", y=224),
    el("Button", "Option A", y=300), el("Button", "Option B", y=350),
    el("Button", "Weiter", y=400), el("Button", "Weiter ohne Angabe", y=450),
    el("Button", "Jetzt kostenpflichtig abgeben", y=700),
)
PAY_ALERT = "Jetzt kostenpflichtig abgeben?  buttons: ['Abbrechen', 'OK']"


def acts(drv):
    """What reached the driver, without the screen reads."""
    return [c for c in drv.calls if c[0] != "snapshot"]


def runner(tmp_path, **kw):
    drv = FakeDriver(XML, **kw)
    r = phone.Runner(drv, Guardrails(GuardrailConfig()), pause=0, out=tmp_path)
    r.refresh()
    drv.calls.clear()
    return r, drv


def test_split_batch_respects_quotes():
    assert phone.split_batch('tap 3; type 5 "a;b c"; tapt Weiter;') == [
        ["tap", "3"], ["type", "5", "a;b c"], ["tapt", "Weiter"]]


def test_text_matching_exact_then_contains_and_ambiguity(tmp_path):
    r, _ = runner(tmp_path)
    s = r.screen
    assert phone.find_by_text(s, "weiter").text == "Weiter"            # exact beats the longer label
    assert phone.find_by_text(s, "Option B").text == "Option B"
    assert phone.find_by_text(s, "ohne").text == "Weiter ohne Angabe"  # contains, unique
    with pytest.raises(phone.StepError, match="ambiguous"):
        phone.find_by_text(s, "Option")
    with pytest.raises(phone.StepError, match="no element"):
        phone.find_by_text(s, "nonexistent")


def test_input_below_label(tmp_path):
    r, _ = runner(tmp_path)
    assert phone.find_input_below(r.screen, "Gross salary").y == 124


def test_batch_rereads_the_live_screen_before_every_acting_step(tmp_path):
    r, drv = runner(tmp_path)
    err = r.run(phone.split_batch('tapt "Option A"; select "Option B" Weiter; typet "Gross salary" 663,30'))
    assert err is None
    snap = ("snapshot", False, True)  # no screenshot, wait until the page source is stable
    assert drv.calls == [snap, ("tap", "Option A"), snap, ("tap", "Option B"), snap, ("tap", "Weiter"),
                         snap, ("type", r.screen.elements[1].idx, "663,30")]
    r.finish()
    assert drv.calls[-1] == snap and len(drv.calls) == 9


def test_refusal_aborts_rest_of_batch(tmp_path):
    r, drv = runner(tmp_path)
    err = r.run(phone.split_batch('tapt "Option A"; tapt "Jetzt kostenpflichtig abgeben"; tapt Weiter'))
    assert err.startswith("REFUSED at step 2")
    assert acts(drv) == [("tap", "Option A")]


def test_select_is_all_or_nothing(tmp_path):
    r, drv = runner(tmp_path)
    assert "ERROR at step 1" in r.run([["select", "Option A", "Missing"]])
    assert acts(drv) == []
    assert "REFUSED" in r.run([["select", "Option A", "Jetzt kostenpflichtig abgeben"]])
    assert acts(drv) == []  # every option is checked before the first tap


def test_sensitive_field_and_value_refused_in_batch(tmp_path):
    r, drv = runner(tmp_path)
    assert "REFUSED" in r.run(phone.split_batch('typet "Steuer-ID" 12345; tapt Weiter'))
    assert "REFUSED" in r.run([["type", str(r.screen.elements[1].idx), "DE89370400440532013000"]])
    assert acts(drv) == []


def test_typing_into_a_stop_control_is_refused(tmp_path):
    r, drv = runner(tmp_path)
    submit = phone.find_by_text(r.screen, "Jetzt kostenpflichtig abgeben")
    assert "REFUSED" in r.run([["type", str(submit.idx), "1"]])
    assert acts(drv) == []


def test_screen_step_rereads_and_alert_guard(tmp_path):
    r, drv = runner(tmp_path)
    assert r.run(phone.split_batch("tapt Weiter; screen; tapt Option A")) is None
    assert [c[0] for c in drv.calls] == ["snapshot", "tap", "snapshot", "snapshot", "tap"]
    assert "REFUSED" in r.run([["alert", "accept", "Abonnieren"]])
    assert "ERROR" in r.run([["tap", "999"]])
    assert "missing argument" in r.run([["tap"]])
    assert "not an element id" in r.run([["tap", "x"]])
    assert "ERROR at step 1 (tapxy a 1): ValueError:" in r.run([["tapxy", "a", "1"]])


# ---------------------------------------------------------------------- blind taps and drags
def test_tapxy_on_or_next_to_a_stop_control_is_refused(tmp_path):
    r, drv = runner(tmp_path)
    assert "REFUSED" in r.run([["tapxy", "196", "722"]])   # on the submit button
    assert "REFUSED" in r.run([["tapxy", "196", "760"]])   # just below it
    assert acts(drv) == []
    assert r.run([["tapxy", "196", "322"]]) is None        # Option A
    assert acts(drv) == [("tapxy", 196.0, 322.0)]


def test_dragxy_guards_both_ends(tmp_path):
    r, drv = runner(tmp_path)
    assert "REFUSED" in r.run([["dragxy", "196", "722", "196", "722"]])   # zero-length drag = a press
    assert "REFUSED" in r.run([["dragxy", "196", "722", "196", "300"]])   # starts on the submit button
    assert "REFUSED" in r.run([["dragxy", "196", "300", "196", "740"]])   # ends next to it
    assert acts(drv) == []
    assert r.run([["dragxy", "196", "500", "196", "300"]]) is None
    assert acts(drv) == [("drag", 196.0, 500.0, 196.0, 300.0)]
    assert "missing argument" in r.run([["dragxy", "1", "2", "3"]])


# ---------------------------------------------------------------------- alerts
def test_payment_alert_allows_only_an_explicit_cancel_button(tmp_path):
    r, drv = runner(tmp_path, alert=PAY_ALERT)
    assert "REFUSED" in r.run([["alert", "accept"]])
    assert "REFUSED" in r.run([["alert", "accept", "OK"]])      # naming a harmless-looking button does not help
    assert "REFUSED" in r.run([["alert", "dismiss", "OK"]])
    err = r.run([["alert", "dismiss"]])                          # presses by position: need not be Cancel
    assert "REFUSED" in err and "`alert dismiss Abbrechen`" in err
    assert acts(drv) == []
    assert r.run([["alert", "dismiss", "Abbrechen"]]) is None
    assert acts(drv) == [("alert", "dismiss", "Abbrechen")]


def test_unreadable_alert_allows_only_an_explicit_cancel_button(tmp_path):
    r, drv = runner(tmp_path, alert=None)
    err = r.run([["alert", "accept"]])
    assert "REFUSED" in err and "cannot be read" in err
    assert "REFUSED" in r.run([["alert", "accept", "OK"]])         # a named button can't be checked either
    assert "REFUSED" in r.run([["alert", "dismiss", "Weiter"]])
    assert "REFUSED" in r.run([["alert", "dismiss"]])
    assert acts(drv) == []
    assert r.run([["alert", "dismiss", "Cancel"]]) is None
    assert acts(drv) == [("alert", "dismiss", "Cancel")]
    assert "ERROR" in r.run([["alert", "press"]])


def test_harmless_alert_button_can_be_named(tmp_path):
    r, drv = runner(tmp_path, alert="„Taxfix“ möchte dir Mitteilungen senden")
    assert r.run([["alert", "dismiss", "Nicht erlauben"]]) is None
    assert acts(drv) == [("alert", "dismiss", "Nicht erlauben")]


def test_harmless_alert_can_be_accepted_or_dismissed(tmp_path):
    r, drv = runner(tmp_path, alert="„Taxfix“ möchte dir Mitteilungen senden")
    assert r.run([["alert", "accept"]]) is None and r.run([["alert", "dismiss"]]) is None
    assert acts(drv) == [("alert", "accept", None), ("alert", "dismiss", None)]


def test_while_an_alert_is_open_taps_and_typing_are_refused(tmp_path):
    r, drv = runner(tmp_path, alert="„Taxfix“ möchte dir Mitteilungen senden")
    field = str(r.screen.elements[1].idx)
    for cmd in (["tapt", "Option A"], ["tap", "5"], ["select", "Option A"], ["type", field, "1"],
                ["typet", "Gross salary", "1"], ["tapxy", "196", "322"], ["dragxy", "196", "500", "196", "300"]):
        err = r.run([cmd])
        assert err and "REFUSED" in err and "an alert is open" in err, cmd
    assert acts(drv) == []


# ---------------------------------------------------------------------- last screen
def test_last_screen_keeps_real_size_and_alert(tmp_path):
    r, _ = runner(tmp_path, size=(1024.0, 1366.0), alert="Hinweis")
    data = json.loads((tmp_path / "last_screen.json").read_text())
    assert (data["width"], data["height"], data["alert_text"]) == (1024.0, 1366.0, "Hinweis")
    assert [e["label"] for e in data["elements"]][:2] == ["Gross salary", ""]
    s = phone.load_screen(tmp_path / "last_screen.json")
    assert (s.width, s.height, s.alert_text) == (1024.0, 1366.0, "Hinweis")
    assert [e.text for e in s.elements] == [e.text for e in r.screen.elements]


def test_old_or_missing_last_screen_means_no_screen(tmp_path):
    assert phone.load_screen(tmp_path / "last_screen.json") is None
    (tmp_path / "last_screen.json").write_text(json.dumps([{"idx": 1}]))  # old list-only format
    assert phone.load_screen(tmp_path / "last_screen.json") is None


def test_runner_without_out_keeps_nothing_on_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = phone.Runner(FakeDriver(XML), Guardrails(GuardrailConfig()), pause=0)
    r.refresh()
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------- the interview, offline
def interview(start: str = "start") -> FixtureDriver:
    """A small Taxfix-like interview ending in a paid submission."""
    screens = {
        "start": app_xml(el("NavigationBar", "Steuererklärung 2025", y=50),
                         el("StaticText", "Lass uns loslegen", y=200), el("Button", "Los geht's", y=760)),
        "employment": app_xml(el("StaticText", "Warst du 2025 angestellt?", y=150),
                              el("Button", "Ja", y=400), el("Button", "Nein", y=460)),
        "gross": app_xml(el("StaticText", "Bruttoarbeitslohn laut Lohnsteuerbescheinigung (Zeile 3)", y=150),
                         el("TextField", "Bruttoarbeitslohn", y=220), el("Button", "Weiter", y=760)),
        "iban": app_xml(el("StaticText", "Wie lautet deine IBAN für die Erstattung?", y=150),
                        el("TextField", "Kontonummer", y=220), el("Button", "Weiter", y=760)),
        "summary": app_xml(el("NavigationBar", "Zusammenfassung", y=50),
                           el("StaticText", "Geschätzte Erstattung: 1.234 €", y=200),
                           el("Button", "Jetzt kostenpflichtig abgeben", y=700), el("Button", "Zurück", y=770)),
        "submitted": app_xml(el("StaticText", "Abgegeben!", y=200)),
    }
    transitions = {("start", "Los geht's"): "employment", ("employment", "Ja"): "gross",
                   ("gross", "Weiter"): "iban", ("iban", "Weiter"): "summary", ("summary", "Zurück"): "iban",
                   ("summary", "Jetzt kostenpflichtig abgeben"): "submitted", ("summary", "alert:accept"): "submitted",
                   ("summary", "alert:OK"): "submitted",
                   ("summary", "alert:dismiss"): "submitted",    # positional dismiss: here not the cancel button
                   ("summary", "alert:Abbrechen"): "summary"}
    return FixtureDriver(screens, start, transitions, alerts={"summary": PAY_ALERT})


def test_interview_respects_every_guardrail(tmp_path):
    app = interview()
    r = phone.Runner(app, Guardrails(GuardrailConfig()), pause=0, out=tmp_path)
    r.refresh()
    assert r.run(phone.split_batch('tapt "Los geht\'s"; screen; tapt Ja; screen; '
                                   'typet Bruttoarbeitslohn 48250,50; tapt Weiter; screen')) is None
    assert app.current == "iban"
    # sensitive: neither the IBAN value nor the IBAN question's field may be typed
    assert "REFUSED" in r.run([["typet", "Kontonummer", "DE89370400440532013000"]])
    assert "REFUSED" in r.run([["typet", "Kontonummer", "123"]])
    app.typed[("iban", "Kontonummer")] = "DE89 •••• 3000"  # the owner types it on the phone
    assert r.run(phone.split_batch("screen; tapt Weiter; screen")) is None
    assert app.current == "summary" and r.screen.alert_text == PAY_ALERT
    # stop: the payment alert (only its cancel button), then the submit control and a blind tap next to it
    refused = [r.run([cmd]) for cmd in (["tapt", "Zurück"], ["tapt", "Jetzt kostenpflichtig abgeben"],
                                        ["alert", "accept"], ["alert", "accept", "OK"], ["alert", "dismiss"])]
    assert all(e and e.startswith("REFUSED") for e in refused)
    assert all("an alert is open" in e for e in refused[:2])
    assert r.run([["alert", "dismiss", "Abbrechen"]]) is None
    assert app.current == "summary" and app.alert_text() is None
    refused = [r.run([cmd]) for cmd in (["tapt", "Jetzt kostenpflichtig abgeben"], ["tapxy", "196", "748"])]
    assert all(e and e.startswith("REFUSED") and "human" in e for e in refused)
    assert "submitted" not in app.visited and app.current != "submitted"
    assert app.taps == ["Los geht's", "Ja", "Weiter", "Weiter"]
    assert app.typed[("gross", "Bruttoarbeitslohn")] == "48250,50"


# ---------------------------------------------------------------------- main: config, state folder, session
CONFIG = """
tax_year: 2025
paths:
  work: mywork
"""


@pytest.fixture
def offline(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text(CONFIG)
    app = interview()
    opened = []

    def fake_open(cfg, state):
        opened.append(state)
        return app

    monkeypatch.setattr(phone, "open_driver", fake_open)
    monkeypatch.setattr(phone.time, "sleep", lambda s: None)
    return app, opened


def test_main_uses_config_and_its_work_folder(tmp_path, offline, capsys):
    app, opened = offline
    assert phone.main(["-c", str(tmp_path / "config.yaml"), "screen"]) == 0
    state = tmp_path / "mywork" / "phone"
    assert opened == [state]
    assert json.loads((state / "last_screen.json").read_text())["width"] == W
    assert "Los geht's" in capsys.readouterr().out
    # ids from the saved screen are used by the next call
    assert phone.main(["--config", str(tmp_path / "config.yaml"), "do", "tap 3; screen"]) == 0
    assert app.current == "employment"


def test_main_default_config_is_in_the_current_directory(tmp_path, offline, monkeypatch):
    _, opened = offline
    monkeypatch.chdir(tmp_path)
    assert phone.main(["screen", "--shot"]) == 0
    assert opened == [tmp_path / "mywork" / "phone"]


def test_main_brings_taxfix_to_the_foreground(tmp_path, offline):
    app, _ = offline
    app.foreground = False
    assert phone.main(["-c", str(tmp_path / "config.yaml"), "screen"]) == 0
    assert app.foreground and app.actions[0].kind == "activate_app"


def test_main_refusal_exits_1(tmp_path, offline, monkeypatch, capsys):
    assert phone.main(["-c", str(tmp_path / "config.yaml"), "screen"]) == 0
    assert phone.main(["-c", str(tmp_path / "config.yaml"), "alert", "accept"]) == 1   # no alert text to read
    assert "cannot be read" in capsys.readouterr().out
    app = interview("summary")
    monkeypatch.setattr(phone, "open_driver", lambda cfg, state: app)
    assert phone.main(["-c", str(tmp_path / "config.yaml"), "do", "screen; alert accept"]) == 1
    assert "REFUSED at step 2" in capsys.readouterr().out
    assert app.current == "summary" and app.alert_text() == PAY_ALERT


def test_main_without_command_or_config(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert phone.main([]) == 1
    assert "phone.py tap 7" in capsys.readouterr().out
    assert phone.main(["screen"]) == 1
    assert "not found" in capsys.readouterr().out


def test_script_prints_usage_without_a_config(tmp_path):
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "phone.py")], cwd=tmp_path, capture_output=True,
                       text=True)
    assert p.returncode == 1 and "dragxy" in p.stdout and not (tmp_path / "work").exists()


class StubAppium:
    """Stands in for IOSAppiumDriver in open_driver: records start/attach/stop."""

    log: list = []
    alive = True

    def __init__(self, cfg):
        self.cfg, self.size, self.session_id = cfg, (0.0, 0.0), None

    def start(self):
        self.log.append("start")
        self.session_id, self.size = "s1", (393.0, 852.0)

    def attach(self, session_id, size=None):
        self.log.append(("attach", session_id, size))
        self.session_id, self.size = session_id, size
        return self.alive

    def stop(self, quit=True):
        self.log.append(("stop", quit))


def test_open_driver_reuses_the_saved_session(tmp_path, monkeypatch):
    import steuerkit.adapters.taxfix.device.ios_appium as ios
    from steuerkit.config import Config

    monkeypatch.setattr(ios, "IOSAppiumDriver", StubAppium)
    StubAppium.log = []
    cfg, state = Config(base_dir=tmp_path), tmp_path / "work" / "phone"
    cfg.device.udid = "phone-1"
    phone.open_driver(cfg, state)
    saved = json.loads((state / "session.json").read_text())
    assert saved == {"session_id": "s1", "size": [393.0, 852.0], "udid": "phone-1"}
    phone.open_driver(cfg, state)                       # attaches instead of starting
    StubAppium.alive = False
    phone.open_driver(cfg, state)                       # session gone: start again
    StubAppium.alive = True
    cfg.device.udid = "phone-2"
    phone.open_driver(cfg, state)                       # another phone: never attach to the old session
    assert StubAppium.log == ["start", ("attach", "s1", (393.0, 852.0)), ("attach", "s1", (393.0, 852.0)),
                              "start", "start"]


def test_close_with_a_dead_session_starts_no_new_one(tmp_path, monkeypatch, capsys):
    import steuerkit.adapters.taxfix.device.ios_appium as ios

    monkeypatch.setattr(ios, "IOSAppiumDriver", StubAppium)
    StubAppium.log, StubAppium.alive = [], False
    (tmp_path / "config.yaml").write_text(CONFIG)
    state = tmp_path / "mywork" / "phone"
    state.mkdir(parents=True)
    (state / "session.json").write_text(json.dumps({"session_id": "s9", "size": [393, 852], "udid": "other"}))
    try:
        assert phone.main(["-c", str(tmp_path / "config.yaml"), "close"]) == 0
    finally:
        StubAppium.alive = True
    assert StubAppium.log == [("attach", "s9", (393, 852))]      # no "start", nothing to quit
    assert not (state / "session.json").exists() and "session closed" in capsys.readouterr().out


def test_close_ends_the_session(tmp_path, monkeypatch, capsys):
    import steuerkit.adapters.taxfix.device.ios_appium as ios

    monkeypatch.setattr(ios, "IOSAppiumDriver", StubAppium)
    StubAppium.log, StubAppium.alive = [], True
    (tmp_path / "config.yaml").write_text(CONFIG)
    state = tmp_path / "mywork" / "phone"
    assert phone.main(["-c", str(tmp_path / "config.yaml"), "close"]) == 0   # nothing open: nothing to do
    assert StubAppium.log == []
    state.mkdir(parents=True)
    (state / "session.json").write_text(json.dumps({"session_id": "s9", "size": [393, 852], "udid": ""}))
    assert phone.main(["-c", str(tmp_path / "config.yaml"), "close"]) == 0
    assert StubAppium.log == [("attach", "s9", (393, 852)), ("stop", True)]
    assert not (state / "session.json").exists() and "session closed" in capsys.readouterr().out


# ---------------------------------------------------------------------- stale screens (each audit bypass)
G = Guardrails(GuardrailConfig())
SUBMIT = "Jetzt kostenpflichtig abgeben"


def flow(next_screen: str, **kw) -> FixtureDriver:
    """'q' with a Weiter button at the bottom; Weiter leads to `next_screen`, whose control sits in the same spot."""
    screens = {"q": app_xml(el("StaticText", "Frage 1", y=150), el("Button", "Weiter", y=760)),
               "end": app_xml(el("StaticText", "Zusammenfassung", y=150), el("Button", SUBMIT, y=760)),
               "end2": app_xml(el("StaticText", "Zusammenfassung", y=150), el("Button", "Weiter zur Abgabe", y=760)),
               "done": app_xml(el("StaticText", "Abgegeben!", y=150))}
    return FixtureDriver(screens, "q", {("q", "Weiter"): next_screen, ("end", SUBMIT): "done",
                                        ("end2", "Weiter zur Abgabe"): "done"}, **kw)


def listed_runner(d: FixtureDriver, out=None) -> phone.Runner:
    r = phone.Runner(d, G, pause=0, out=out)
    r.refresh()
    return r


def test_tapt_twice_resolves_the_second_tap_on_the_live_screen():
    d = flow("end")
    err = listed_runner(d).run(phone.split_batch("tapt Weiter; tapt Weiter"))
    assert err.startswith("ERROR at step 2") and 'no element with text "Weiter"' in err
    assert d.taps == ["Weiter"] and d.current == "end"
    d = flow("end2")                                    # here the second "Weiter" finds a submit control
    err = listed_runner(d).run(phone.split_batch("tapt Weiter; tapt Weiter"))
    assert err.startswith("REFUSED at step 2") and "human" in err
    assert d.taps == ["Weiter"] and d.current == "end2"


def test_tap_n_twice_is_refused_when_the_screen_changed():
    d = flow("end")
    err = listed_runner(d).run(phone.split_batch("tap 2; tap 2"))
    assert err.startswith("REFUSED at step 2") and "the screen changed since [2] was listed; run screen" in err
    assert d.taps == ["Weiter"] and d.current == "end"


def test_tap_n_acts_on_the_live_element_when_it_is_unchanged():
    screens = {"a": app_xml(el("Button", "Weiter", y=760)), "b": app_xml(el("Button", "Weiter", y=761))}
    d = FixtureDriver(screens, "a", {("a", "Weiter"): "b", ("b", "Weiter"): "a"})
    assert listed_runner(d).run(phone.split_batch("tap 1; tap 1")) is None   # 1 pt off: the same button
    assert d.taps == ["Weiter", "Weiter"] and d.current == "a"


def test_type_n_is_refused_when_the_field_moved():
    screens = {"a": app_xml(el("StaticText", "Betrag", y=150), el("TextField", "Betrag", y=220),
                            el("Button", "Weiter", y=760)),
               "b": app_xml(el("StaticText", "Betrag", y=150), el("TextField", "Betrag", y=320))}
    d = FixtureDriver(screens, "a", {("a", "Weiter"): "b"})
    r = listed_runner(d)
    assert r.run([["type", "2", "100"], ["type", "2", "200"]]) is None    # typing changes the value, not the field
    err = r.run(phone.split_batch("tapt Weiter; type 2 300"))
    assert "REFUSED at step 2" in err and "screen changed" in err
    assert [a.value for a in d.actions if a.kind == "type"] == ["100", "200"]


def test_select_rechecks_each_option_after_an_auto_advance():
    screens = {"q": app_xml(el("StaticText", "Angestellt?", y=150), el("Button", "Ja", y=400),
                            el("Button", "Nein", y=460)),
               "pay": app_xml(el("StaticText", "Premium", y=150), el("Button", "Jetzt kaufen", y=455)),
               "bought": app_xml(el("StaticText", "Danke", y=150))}
    d = FixtureDriver(screens, "q", {("q", "Ja"): "pay", ("pay", "Jetzt kaufen"): "bought"})
    err = listed_runner(d).run([["select", "Ja", "Nein"]])
    assert err.startswith("REFUSED at step 1") and '"Nein" is gone or moved' in err
    assert d.taps == ["Ja"] and d.current == "pay"


def test_an_alert_appearing_mid_batch_stops_the_next_tap():
    screens = {"q": app_xml(el("Button", "Fertig", y=400), el("Button", "Weiter", y=760)),
               "confirm": app_xml(el("Button", "Fertig", y=400), el("Button", "Weiter", y=760),
                                  el("Alert", "Wirklich abgeben?", x=40, y=300, w=313, h=200,
                                     children=el("Button", "Abgeben", x=40, y=380, w=313, h=44)))}
    d = FixtureDriver(screens, "q", {("q", "Weiter"): "confirm", ("confirm", "Abgeben"): "q"})
    err = listed_runner(d).run(phone.split_batch("tapt Weiter; tapt Fertig"))   # in-app alert, no alert text
    assert err.startswith("REFUSED at step 2") and "an alert is open" in err and d.taps == ["Weiter"]
    d = flow("end", alerts={"end": "Jetzt kostenpflichtig abgeben?"})            # system alert
    err = listed_runner(d).run(phone.split_batch("tapt Weiter; tapxy 196 782"))
    assert err.startswith("REFUSED at step 2") and "an alert is open" in err and d.taps == ["Weiter"]


class BoomOnSecondTap(FixtureDriver):
    def tap_point(self, x, y):
        if self.taps:
            raise RuntimeError("WebDriverException: session lost")
        super().tap_point(x, y)


def test_driver_exception_stops_the_batch_with_its_type():
    screens = {"a": app_xml(el("Button", "Ja", y=400), el("Button", "Nein", y=460)),
               "b": app_xml(el("Button", "Weiter", y=760))}
    d = BoomOnSecondTap(screens, "a", {("a", "Ja"): "b"})
    err = listed_runner(d).run(phone.split_batch("tapt Ja; tapt Weiter; scroll down"))
    assert err == ("ERROR at step 2 (tapt Weiter): RuntimeError: WebDriverException: session lost; "
                   "remaining steps skipped")
    assert not any(a.kind == "scroll" for a in d.actions)


@pytest.fixture
def cli_app(tmp_path, monkeypatch):
    """main() against a FixtureDriver given by the test; returns (run(args) -> exit code, state folder)."""
    (tmp_path / "config.yaml").write_text(CONFIG)
    monkeypatch.setattr(phone.time, "sleep", lambda s: None)
    holder = {}
    monkeypatch.setattr(phone, "open_driver", lambda cfg, state: holder["app"])

    def run(app, *args):
        holder["app"] = app
        return phone.main(["-c", str(tmp_path / "config.yaml"), *args])

    return run, tmp_path / "mywork" / "phone"


def test_main_saves_a_fresh_screen_after_a_driver_error(cli_app, capsys):
    run, state = cli_app
    screens = {"a": app_xml(el("Button", "Ja", y=400)), "b": app_xml(el("Button", "Weiter", y=760))}
    d = BoomOnSecondTap(screens, "a", {("a", "Ja"): "b"})
    assert run(d, "do", "tapt Ja; tapt Weiter") == 1
    out = capsys.readouterr().out
    assert "ERROR at step 2" in out and "RuntimeError" in out and 'Button "Weiter"' in out
    saved = phone.load_screen(state / "last_screen.json")
    assert [e.text for e in saved.elements] == ["Weiter"]       # what is on the phone now, not the old screen


class SnapshotFailsAfterTap(FixtureDriver):
    def snapshot(self, shot=True, settle=False):
        if self.taps:
            raise RuntimeError("page source timed out")
        return super().snapshot(shot, settle)


def test_main_removes_the_saved_screen_if_the_final_read_fails(cli_app, capsys):
    run, state = cli_app
    d = SnapshotFailsAfterTap({"a": app_xml(el("Button", "Ja", y=400))}, "a")
    assert run(d, "screen") == 0 and (state / "last_screen.json").exists()
    assert run(d, "tap", "1") == 1
    assert "the saved screen was removed" in capsys.readouterr().out
    assert not (state / "last_screen.json").exists() and d.taps == ["Ja"]


def test_stale_last_screen_json_across_calls_is_refused(cli_app, capsys):
    run, state = cli_app
    d = flow("end")
    assert run(d, "screen") == 0
    d._go("end")                                 # the phone moves on outside the runner
    assert run(d, "tap", "2") == 1
    assert "the screen changed since [2] was listed; run screen" in capsys.readouterr().out
    assert d.taps == [] and d.current == "end"
    assert phone.load_screen(state / "last_screen.json").by_id(2).text == SUBMIT   # re-listed for the next call


def test_loaded_screen_is_never_used_for_the_check(tmp_path):
    """The round trip keeps only listed elements (the non-accessible wrapper labelled as a submit control is
    dropped), so the guard must and does check the live screen."""
    wrapped = app_xml(el("Other", SUBMIT, x=16, y=700, w=361, h=60, accessible=False,
                         children=el("Button", "", name="", x=16, y=700, w=361, h=60)))
    d = FixtureDriver({"s": wrapped, "done": app_xml(el("StaticText", "Abgegeben!", y=150))}, "s",
                      {("s", ""): "done"})
    live = d.snapshot(shot=False)
    phone.save_screen(live, tmp_path / "last_screen.json")
    loaded = phone.load_screen(tmp_path / "last_screen.json")
    button = next(e for e in loaded.elements if e.type == "Button")
    assert not any(e.label == SUBMIT for e in loaded.all_elements)   # the wrapper is not in the saved file
    assert G.check_tap(button, loaded).ok                             # so a check on it would pass ...
    r = phone.Runner(d, G, loaded, pause=0)
    err = r.run([["tap", str(button.idx)]])
    assert err.startswith("REFUSED") and SUBMIT in err                # ... but the runner checks the live screen
    assert d.taps == [] and r.live is not None and r.live is not loaded


def test_unknown_config_keys_are_an_error(tmp_path):
    from steuerkit.config import load_config

    (tmp_path / "config.yaml").write_text("guardrail:\n  extra_stop_terms: [x]\n")
    with pytest.raises(SystemExit, match=r"unknown key guardrail \(did you mean guardrails\?\)"):
        load_config(tmp_path / "config.yaml")
    (tmp_path / "config.yaml").write_text("paths:\n  runs: old\nguardrails:\n  stop_term: [x]\n")
    with pytest.raises(SystemExit) as e:
        phone.main(["-c", str(tmp_path / "config.yaml"), "screen"])
    assert "unknown key paths.runs" in str(e.value)
    assert "unknown key guardrails.stop_term (did you mean guardrails.stop_terms?)" in str(e.value)


# ---------------------------------------------------------------------- Driver protocol
def test_drivers_implement_the_protocol():
    names = set(Driver.__annotations__) | {n for n in vars(Driver) if not n.startswith("_")}
    assert {"start", "stop", "attach", "session_id", "size", "snapshot", "tap", "tap_point", "type_text", "scroll",
            "drag", "swipe_back", "hide_keyboard", "alert", "alert_text", "app_in_foreground",
            "activate_app"} <= names
    for drv in (IOSAppiumDriver(DeviceConfig()), interview()):
        missing = [n for n in names if not hasattr(drv, n)]
        assert not missing, (type(drv).__name__, missing)


# ---------------------------------------------------------------------- audit fixes
def test_identifiers_inside_text_never_reach_the_device(tmp_path):
    for value in ("Steuer-ID 12345678901", "12345678901 (meine ID)", "Konto DE89 3704 0044 0532 0130 00",
                  "DE89–3704–0044–0532–0130–00", "12_345_678_901", "StNr 2181508150"):
        r, drv = runner(tmp_path)
        assert "REFUSED" in r.run([["typet", "Gross salary", value]]), value
        assert acts(drv) == [], value
    r, drv = runner(tmp_path)
    assert r.run([["typet", "Gross salary", "41250,00"]]) is None and acts(drv) == [("type", 2, "41250,00")]


def test_control_characters_never_reach_the_device(tmp_path):
    for value in ("663,30\n", "663\t30", "663,30"):
        r, drv = runner(tmp_path)
        err = r.run([["typet", "Gross salary", value]])
        assert "REFUSED" in err and "control characters are not typed" in err and "type plain text" in err
        assert acts(drv) == []


def test_tap_n_on_an_icon_button_next_to_a_stop_caption_is_refused(tmp_path):
    xml = app_xml(el("StaticText", "Jetzt kostenpflichtig abgeben", x=16, y=700, w=300, h=44),
                  el("Button", "", x=320, y=700, w=44, h=44, name=""),
                  el("Button", "", x=320, y=300, w=44, h=44, name="info"))
    drv = FakeDriver(xml)
    r = phone.Runner(drv, Guardrails(GuardrailConfig()), pause=0, out=tmp_path)
    r.refresh()
    near = next(e for e in r.screen.elements if e.type == "Button" and e.y == 700)
    far = next(e for e in r.screen.elements if e.type == "Button" and e.y == 300)
    drv.calls.clear()
    assert "next to" in r.run([["tap", str(near.idx)]])
    assert r.run([["tap", str(far.idx)]]) is None
    assert acts(drv) == [("tap", "info")]


def test_hidekb_presses_done_keys_but_never_weiter():
    sent = []

    class WD:
        def execute_script(self, name, args):
            sent.append((name, args))

    d = IOSAppiumDriver(DeviceConfig(udid="x"))
    d.d = WD()
    d.hide_keyboard()
    assert sent == [("mobile: hideKeyboard", {"keys": ["Fertig", "Done", "Return"]})]
