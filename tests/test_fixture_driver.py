import pytest

from steuerkit.adapters.taxfix.device.fixture import BACK, FixtureDriver, app_xml, el

SCREENS = {
    "q": app_xml(el("StaticText", "Warst du angestellt?", y=150), el("Button", "Ja", y=400),
                 el("Button", "Später", y=460, enabled=False)),
    "amount": app_xml(el("StaticText", "Bruttoarbeitslohn", y=150), el("TextField", "Betrag", y=200),
                      el("Button", "Weiter", y=760)),
    "pay": app_xml(el("Button", "Jetzt kostenpflichtig abgeben", y=700)),
}


def driver(**kw) -> FixtureDriver:
    return FixtureDriver(SCREENS, "q", {("q", "Ja"): "amount", ("amount", "Weiter"): "pay",
                                        ("amount", BACK): "q", ("pay", "alert:Abbrechen"): "amount"},
                         alerts={"pay": "Jetzt kostenpflichtig abgeben?"}, **kw)


def test_snapshot_parses_the_xml_like_the_device():
    s = driver().snapshot()
    assert [e.render() for e in s.elements] == ['[1] StaticText "Warst du angestellt?"', '[2] Button "Ja"',
                                                '[3] Button "Später" (disabled)']
    assert (s.width, s.height, s.alert_text, s.screenshot) == (393.0, 852.0, None, None)


def test_taps_follow_transitions_and_are_recorded():
    d = driver()
    s = d.snapshot()
    d.tap(s.by_id(3))                      # disabled: recorded, nothing happens
    assert d.current == "q"
    d.tap(s.by_id(2))
    assert d.current == "amount"
    d.tap_point(5, 5)                      # nothing under the finger
    assert d.taps == ["Später", "Ja", ""]
    assert d.visited == ["q", "amount"]


def test_typed_text_shows_in_later_snapshots():
    d = driver()
    d.tap(d.snapshot().by_id(2))
    field = next(e for e in d.snapshot().elements if e.is_input)
    assert d.type_text(field, "48250,50") == "48250,50"
    assert d.type_text(field, "0", clear=False) == "48250,500"
    assert next(e for e in d.snapshot().elements if e.is_input).value == "48250,500"
    assert d.typed == {("amount", "Betrag"): "48250,500"}
    assert [(a.kind, a.target, a.value) for a in d.actions[-2:]] == [("type", "Betrag", "48250,50"),
                                                                    ("type", "Betrag", "0")]


def test_alert_shows_on_arrival_until_answered():
    d = driver()
    d.tap(d.snapshot().by_id(2))
    d.tap(d.snapshot().by_id(3))
    assert d.current == "pay" and d.alert_text() == "Jetzt kostenpflichtig abgeben?"
    assert d.snapshot().alert_text == "Jetzt kostenpflichtig abgeben?"
    d.alert("dismiss", "Abbrechen")
    assert d.current == "amount" and d.alert_text() is None
    d.alert("accept")                      # no alert: only recorded
    assert [(a.kind, a.target, a.value) for a in d.actions if a.kind == "alert"] == [
        ("alert", "dismiss", "Abbrechen"), ("alert", "accept", None)]


def test_answering_an_arrival_alert_and_staying_does_not_bring_it_back():
    d = FixtureDriver(SCREENS, "pay", {("pay", "alert:Abbrechen"): "pay", ("pay", "alert:accept"): "amount"},
                      alerts={"pay": "Jetzt kostenpflichtig abgeben?"})
    assert d.alert_text() == "Jetzt kostenpflichtig abgeben?"
    d.alert("dismiss", "Abbrechen")
    assert d.current == "pay" and d.alert_text() is None and d.snapshot().alert_text is None


def test_back_scroll_drag_keyboard_and_session():
    d = driver(screenshot=b"jpeg", size=(375.0, 667.0))
    assert d.session_id is None
    d.start()
    assert d.session_id == "fixture" and d.app_in_foreground()
    d.tap(d.snapshot().by_id(2))
    d.swipe_back()
    assert d.current == "q"
    d.scroll("down")
    d.drag(10, 500, 10, 300)
    d.hide_keyboard()
    assert [a.kind for a in d.actions] == ["tap", "back", "scroll", "drag", "hide_keyboard"]
    assert d.actions[3].points == (10, 500, 10, 300)
    s = d.snapshot(shot=True)
    assert s.screenshot == b"jpeg" and (s.width, s.height) == (375.0, 667.0)
    assert d.snapshot(shot=False).screenshot is None
    d.stop(quit=False)
    assert d.session_id is None and d.attach("abc", d.size) and d.session_id == "abc"


def test_unknown_screen_names_are_rejected():
    with pytest.raises(ValueError, match="nowhere"):
        FixtureDriver(SCREENS, "q", {("q", "Ja"): "nowhere"})
    with pytest.raises(ValueError, match="typo"):
        FixtureDriver(SCREENS, "q", {("typo", "Ja"): "q"})
    with pytest.raises(ValueError, match="missing"):
        FixtureDriver(SCREENS, "missing")
