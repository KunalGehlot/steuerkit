from fakes import H, W, app_xml, el

from steuerkit.adapters.taxfix.device.screen import parse_page_source
from steuerkit.numbers import looks_like_date, parse_date, parse_number


def test_parse_number_german_and_english():
    assert parse_number("1.234,56") == 1234.56
    assert parse_number("-89,00") == -89.0
    assert parse_number("89,00-") == -89.0
    assert parse_number("1,234.56") == 1234.56
    assert parse_number("1234.56") == 1234.56
    assert parse_number("1.234") == 1234.0  # German thousands
    assert parse_number("12,5") == 12.5
    assert parse_number("220") == 220.0
    assert parse_number("48.250,50 €") == 48250.5
    assert parse_number("12.03.2025") is None
    assert parse_number("Ja") is None
    assert parse_number(True) is None
    assert parse_number(17) == 17.0


def test_parse_date():
    assert str(parse_date("14.03.2025")) == "2025-03-14"
    assert str(parse_date("14.03.25")) == "2025-03-14"
    assert str(parse_date("2025-03-14")) == "2025-03-14"
    assert parse_date("hello") is None
    assert looks_like_date("01.10.2025") and not looks_like_date("1234,56")


def test_compact_screen_orders_filters_and_numbers_elements():
    xml = app_xml(
        el("Button", "Weiter", y=760),
        el("StaticText", "Wie hoch war dein Bruttoarbeitslohn?", y=150),
        el("TextField", "Bruttoarbeitslohn", "", y=220),
        el("StaticText", "offscreen", y=2000),
        el("Other", "", y=300, accessible=False),  # unlabeled container: dropped
        el("Cell", "Arbeitsmittel", y=400, children=el("StaticText", "Arbeitsmittel", y=405, h=30)),
        el("Button", "Später", y=800, enabled=False),
        keyboard=True,
    )
    s = parse_page_source(xml, W, H)
    texts = [e.text for e in s.elements]
    assert texts == ["Wie hoch war dein Bruttoarbeitslohn?", "Bruttoarbeitslohn", "Arbeitsmittel", "Weiter", "Später"]
    assert [e.idx for e in s.elements] == [1, 2, 3, 4, 5]
    assert s.keyboard is True
    assert all(e.type != "Key" for e in s.elements)  # keyboard keys never shown
    r = s.render()
    assert '[2] TextField "Bruttoarbeitslohn" value=""' in r
    assert '[5] Button "Später" (disabled)' in r
    assert "keyboard shown" in r


def test_screen_keeps_every_element_for_the_guards_but_lists_only_useful_ones():
    xml = app_xml(el("Other", "Jetzt kaufen", y=700, h=60, accessible=False,
                     children=el("Button", "", name="", y=700, h=60)))
    s = parse_page_source(xml, W, H)
    assert [e.type for e in s.elements] == ["Button"]
    assert any(e.label == "Jetzt kaufen" for e in s.all_elements)
