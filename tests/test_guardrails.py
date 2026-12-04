from fakes import H, W, app_xml, el

from steuerkit.adapters.taxfix.guardrails import Guardrails
from steuerkit.config import GuardrailConfig
from steuerkit.adapters.taxfix.device.screen import parse_page_source

G = Guardrails(GuardrailConfig())


def screen(*children, **kw):
    return parse_page_source(app_xml(*children, **kw), W, H)


def by_text(s, text):
    return next(e for e in s.elements if e.text == text)


def test_submit_and_payment_controls_blocked_navigation_allowed():
    s = screen(el("Button", "Jetzt kostenpflichtig abgeben", y=700), el("Button", "Weiter", y=760),
               el("Button", "Abonnieren", y=600), el("Button", "Später", y=650), el("Button", "Zahlen prüfen", y=550))
    assert not G.check_tap(by_text(s, "Jetzt kostenpflichtig abgeben"), s).ok
    assert not G.check_tap(by_text(s, "Abonnieren"), s).ok
    assert G.check_tap(by_text(s, "Weiter"), s).ok
    assert G.check_tap(by_text(s, "Später"), s).ok
    assert G.check_tap(by_text(s, "Zahlen prüfen"), s).ok  # "Zahlen" = numbers, not paying


def test_prepare_for_submission_is_blocked_but_deadline_text_is_not():
    s = screen(el("Button", "Zur Abgabe vorbereiten", y=700), el("Button", "Prepare for submission", y=600),
               el("Button", "Weiter zur Abgabe", y=500), el("Button", "Abgabefrist ansehen", y=400))
    assert not G.check_tap(by_text(s, "Zur Abgabe vorbereiten"), s).ok
    assert not G.check_tap(by_text(s, "Prepare for submission"), s).ok
    assert not G.check_tap(by_text(s, "Weiter zur Abgabe"), s).ok
    assert G.check_tap(by_text(s, "Abgabefrist ansehen"), s).ok   # "deadline", not a submission control


def test_tap_inside_a_big_tappable_stop_cell_is_blocked():
    s = screen(el("Cell", "Premium jetzt kaufen", x=16, y=500, w=361, h=150,
                  children=el("StaticText", "Mehr erfahren", x=30, y=600, w=200, h=20)))
    child = next(e for e in s.elements if e.text == "Mehr erfahren")
    assert 361 * 150 > 0.15 * W * H                     # bigger than the small-element limit
    assert not G.check_tap(child, s).ok
    assert not G.check_tap_point(child.cx, child.cy, s).ok


def test_a_stop_control_elsewhere_does_not_block_other_taps():
    s = screen(el("Other", "", x=0, y=0, w=W, h=H, accessible=False,
                  children=el("Button", "Weiter", y=400) + el("Button", "Jetzt kaufen", y=700)))
    assert G.check_tap(by_text(s, "Weiter"), s).ok
    assert G.check_tap_point(196, 422, s).ok


def test_label_less_button_with_a_stop_caption_off_centre_is_blocked():
    s = screen(el("Button", "", name="", x=16, y=700, w=361, h=60,
                  children=el("StaticText", "Abgeben", x=30, y=705, w=80, h=20)))
    button = next(e for e in s.elements if e.type == "Button")
    assert not by_text(s, "Abgeben").contains(button.cx, button.cy)   # the caption is off-centre
    v = G.check_tap(button, s)
    assert not v.ok and "inside the tapped Button" in v.reason


def test_field_with_a_clear_button_child_can_be_typed_into():
    s = screen(el("TextField", "Betrag", y=300, children=el("Button", "Text löschen", x=340, y=310, w=24, h=24)))
    field = next(e for e in s.all_elements if e.type == "TextField")
    assert G.check_tap(field, s).ok


def test_wrapped_unlabelled_button_is_blocked_on_the_live_screen():
    s = screen(el("Other", "Jetzt kostenpflichtig abgeben", x=16, y=700, w=361, h=60, accessible=False,
                  children=el("Button", "", name="", x=16, y=700, w=361, h=60)))
    button = next(e for e in s.elements if e.type == "Button")
    assert not G.check_tap(button, s).ok


def test_tap_point_ignores_the_internal_name_of_a_nearby_input():
    s = screen(el("StaticText", "Bruttolohn", y=200), el("TextField", "", name="submit-answer", y=240),
               el("Button", "OK", y=300, w=80))
    assert G.check_tap_point(50, 290, s).ok
    assert G.check_tap(next(e for e in s.elements if e.is_input), s).ok


def test_label_inside_a_buy_button_is_blocked():
    s = screen(el("Other", "Premium", y=700, h=60, children=el("StaticText", "Jetzt kaufen", y=710, h=30)))
    label = next(e for e in s.all_elements if e.label == "Jetzt kaufen")
    assert not G.check_tap(label, s).ok


def test_tap_point_next_to_submit_is_blocked():
    s = screen(el("Button", "Steuererklärung einreichen", y=700, h=50))
    assert not G.check_tap_point(200, 725, s).ok      # on it
    assert not G.check_tap_point(200, 760, s).ok      # just below it
    assert G.check_tap_point(200, 300, s).ok          # far away


def test_alert_buttons():
    note_de, note_en = "„Taxfix“ möchte dir Mitteilungen senden", "“Taxfix” Would Like to Send You Notifications"
    assert G.check_alert("dismiss", "Nicht erlauben", note_de).ok
    assert G.check_alert("accept", "Erlauben", note_de).ok        # a notification prompt is harmless
    assert G.check_alert("accept", None, note_en).ok and G.check_alert("dismiss", None, note_en).ok
    assert not G.check_alert("accept", "Kaufen", "Bestätige deinen Kauf").ok
    assert not G.check_alert("accept", None, "Möchtest du das Konto löschen?").ok


def test_stop_alert_allows_only_an_explicit_cancel_button():
    text = "Jetzt kostenpflichtig abgeben?  buttons: ['OK', 'Später', 'Abbrechen']"
    assert not G.check_alert("accept", None, text).ok
    assert not G.check_alert("accept", "OK", text).ok       # a harmless-looking label does not help
    assert not G.check_alert("dismiss", "OK", text).ok      # a named button is pressed whatever the action
    assert not G.check_alert("dismiss", None, text).ok      # plain dismiss presses by position: not always Cancel
    for label in ("Abbrechen", "abbrechen", " Cancel ", "Später", "Nicht jetzt", "Don't Allow", "Don’t allow"):
        assert G.check_alert("dismiss", label, text).ok, label
    assert not G.check_alert("dismiss", "Abbrechen und abgeben", text).ok   # exact match only


def test_unreadable_alert_allows_only_an_explicit_cancel_button():
    assert not G.check_alert("dismiss", None, None).ok
    assert not G.check_alert("accept", None, None).ok
    assert not G.check_alert("dismiss", "OK", None).ok
    assert G.check_alert("dismiss", "Abbrechen", None).ok
    assert "cannot be read" in G.check_alert("dismiss", None, None).reason
    for blank in ("", "  \u200b ", "  buttons: ['OK', 'Abbrechen']"):     # no message, or only its buttons
        assert not G.check_alert("accept", None, blank).ok and not G.check_alert("dismiss", None, blank).ok
        assert G.check_alert("dismiss", "Abbrechen", blank).ok


def test_cancel_terms_are_configurable():
    g = Guardrails(GuardrailConfig(cancel_terms=["Verwerfen"]))
    assert g.check_alert("dismiss", "verwerfen", None).ok and not g.check_alert("dismiss", "Abbrechen", None).ok


REFUSE = [
    "Senden", "An das Finanzamt senden", "Send tax return", "File now", "File my tax return", "Weiter zur Zahlung",
    "Zur Kasse", "Continue to payment", "Payment method", "Zahlungsart wählen", "39,99 € zahlen", "Jahresabo starten",
    "Abonnement abschließen", "Kostenlos testen", "Start free trial", "Upgrade", "Entfernen", "Konto entfernen",
    "Remove", "Kauf abschließen", "Log off", "I confirm that the information is correct", "I declare",
    "I hereby certify", "Ich bestätige, dass die Angaben korrekt sind", "Ich bestätige\ndie Richtigkeit",
    "Vollmacht erteilen", "Ich stimme zu", "Ich stimme den Bedingungen zu", "AGB akzeptieren", "Accept terms",
    "Accept the conditions", "Jetzt kostenpflichtig abgeben", "Abonnieren", "Kaufen", "Pay now", "Löschen",
    "Abmelden", "Sign out",
]
ALLOW = [
    "Weiter", "Zurück", "Ja", "Nein", "Bestätigen", "Confirm", "Speichern", "Save", "Später", "Zahlen prüfen",
    "Unterhaltszahlungen", "Hast du Zahlungen erhalten?", "Payments received", "Krankenkasse", "Zur Krankenkasse",
    "Purchase of work items", "Kauf und Verkauf", "Abgabefrist ansehen", "Musst du Steuer zahlen?",
    "Arbeitsmittel", "„Taxfix“ möchte dir Mitteilungen senden", "“Taxfix” Would Like to Send You Notifications",
]


def test_stop_vocabulary_refuses_these():
    missed = [t for t in REFUSE if not G.stop_match(t)]
    assert not missed


def test_stop_vocabulary_allows_ordinary_navigation():
    wrong = [(t, G.stop_match(t)) for t in ALLOW if G.stop_match(t)]
    assert not wrong


def test_text_is_normalised_before_matching():
    import unicodedata

    assert G.stop_match(unicodedata.normalize("NFD", "Löschen"))          # decomposed ö
    assert G.stop_match("Abge\u200bben") and G.stop_match("Abge\u2060ben") and G.stop_match("Abge\ufeffben")
    assert G.stop_match("Kosten\u00adpflichtig abgeben")                  # soft hyphen
    assert G.stop_match("Jetzt\u00a0zahlen") and G.stop_match("Jetzt \n\t zahlen")
    assert G.stop_match("ＡＢＧＥＢＥＮ")                                   # full-width letters (NFKC)
    assert G.stop_match("KAUF ABSCHLIESSEN") and G.stop_match("Abonnement abschliessen")  # ß written as ss
    assert G.check_alert("dismiss", "SCHLIESSEN", None).ok
    assert G.is_sensitive_value("DE89\u00a03704\u00a00044\u00a00532\u00a00130\u00a000")
    s = screen(el("StaticText", "Deine Steuer\u200b-ID", y=150), el("TextField", "", y=220, name="answer"))
    assert G.is_sensitive_field(next(e for e in s.elements if e.is_input), s)
    assert G.check_alert("dismiss", "Ab\u00adbrechen", None).ok


def test_extra_terms_add_to_the_defaults_and_plain_lists_replace_them():
    g = Guardrails(GuardrailConfig(extra_stop_terms=[r"\bfreischalten\b"], extra_sensitive_field_terms=["geheim"],
                                   extra_sensitive_value_patterns=[r"^X-\d{4}$"]))
    assert g.stop_match("Jetzt freischalten") and g.stop_match("Jetzt kostenpflichtig abgeben")
    assert g.is_sensitive_value("X-1234") and g.is_sensitive_value("DE89370400440532013000")
    s = screen(el("StaticText", "Geheimzahl", y=150), el("TextField", "", y=220, name="a"))
    assert g.is_sensitive_field(next(e for e in s.elements if e.is_input), s)
    replaced = Guardrails(GuardrailConfig(stop_terms=[r"\bfreischalten\b"]))
    assert replaced.stop_match("Jetzt freischalten") and not replaced.stop_match("Jetzt kostenpflichtig abgeben")


def test_sensitive_fields_and_values():
    s = screen(el("StaticText", "Wie lautet deine Steuer-ID?", y=150), el("TextField", "", "", y=220, name=""),
               el("StaticText", "Bruttoarbeitslohn", y=400), el("TextField", "Betrag", "", y=460))
    fields = [e for e in s.elements if e.type == "TextField"]
    assert G.is_sensitive_field(fields[0], s)
    assert not G.is_sensitive_field(fields[1], s)
    assert G.is_sensitive_value("DE89 3704 0044 0532 0130 00")
    assert G.is_sensitive_value("12 345 678 901")
    assert G.is_sensitive_value("max@example.com")
    assert not G.is_sensitive_value("48250,50")
    assert not G.is_sensitive_value("120")


def test_sensitive_values_with_other_separators_and_case():
    for v in ("de89 3704 0044 0532 0130 00", "DE89-3704-0044-0532-0130-00", "IBAN DE89370400440532013000",
              "IBAN: DE89 3704 0044 0532 0130 00", "DE89.3704.0044.0532.0130.00", "21 815 08150", "2181508150",
              "12345678901", "12/345/67890", "181/815/08155", "1121081508150", "12-345-678-901"):
        assert G.is_sensitive_value(v), v
    for v in ("41250,00", "1.234,56", "1.234.567,89", "01.02.2025", "01/02/2025", "2025-02-01", "120", "35",
              "220 km", "12,5", "2025", "663,30", "48.250,50 €"):
        assert not G.is_sensitive_value(v), v


def test_sensitive_field_terms_in_english_and_bank_account():
    for label in ("Tax ID", "Tax identification number", "Tax number", "Account number", "Bank account",
                  "Kontonummer", "Steuer-Identifikationsnummer"):
        s = screen(el("StaticText", label, y=200, h=20), el("TextField", "", name="submit-answer", y=240))
        assert G.is_sensitive_field(next(e for e in s.elements if e.is_input), s), label


def test_label_left_of_the_field_on_the_same_row_counts():
    def field(label_el):
        s = screen(label_el, el("TextField", "", name="answer", x=90, y=300, w=280, h=44))
        return G.is_sensitive_field(next(e for e in s.elements if e.is_input), s)

    assert field(el("StaticText", "IBAN", x=16, y=300, w=60, h=44))              # left, same row
    assert field(el("StaticText", "PIN", x=16, y=310, w=40, h=20))               # left, overlapping the row
    assert not field(el("StaticText", "IBAN", x=16, y=360, w=60, h=20))          # below: not its label


def test_internal_name_with_submit_is_not_a_stop():
    from steuerkit.adapters.taxfix.guardrails import Guardrails
    from steuerkit.config import GuardrailConfig
    from steuerkit.adapters.taxfix.device.screen import Element, Screen
    g = Guardrails(GuardrailConfig())
    ok = Element(idx=1, type="Button", label="Confirm", value="", enabled=True, x=10, y=700, w=370, h=50,
                 name="answer::submit")
    bad = Element(idx=2, type="Button", label="Submit tax return", value="", enabled=True, x=10, y=600, w=370, h=50)
    sc = Screen(elements=[ok, bad], all_elements=[ok, bad], width=393, height=852)
    assert g.check_tap(ok, sc).ok
    assert not g.check_tap(bad, sc).ok


def test_input_with_internal_submit_name_and_work_items_checkbox_are_allowed():
    from steuerkit.adapters.taxfix.guardrails import Guardrails
    from steuerkit.config import GuardrailConfig
    from steuerkit.adapters.taxfix.device.screen import Element, Screen
    g = Guardrails(GuardrailConfig())
    field = Element(idx=1, type="TextField", label="", value="", enabled=True, x=10, y=300, w=370, h=44,
                    name="submit-answer")
    box = Element(idx=2, type="Button", label="Purchase of work items", value="", enabled=True, x=10, y=400,
                  w=370, h=44)
    buy = Element(idx=3, type="Button", label="Complete purchase", value="", enabled=True, x=10, y=500, w=370, h=44)
    sc = Screen(elements=[field, box, buy], all_elements=[field, box, buy], width=393, height=852)
    assert g.check_tap(field, sc).ok and g.check_tap(box, sc).ok
    assert not g.check_tap(buy, sc).ok


def test_input_labelled_submit_answer_is_allowed():
    from steuerkit.adapters.taxfix.guardrails import Guardrails
    from steuerkit.config import GuardrailConfig
    from steuerkit.adapters.taxfix.device.screen import Element, Screen
    g = Guardrails(GuardrailConfig())
    field = Element(idx=1, type="TextField", label="submit-answer", value="", enabled=True, x=10, y=300,
                    w=370, h=44, name="answers.input")
    sc = Screen(elements=[field], all_elements=[field], width=393, height=852)
    assert g.check_tap(field, sc).ok


def test_more_personal_identifier_fields_are_left_to_the_owner():
    for label in ("Sozialversicherungsnummer", "Rentenversicherungsnummer", "Geburtsdatum", "Telefonnummer",
                  "Date of birth", "Phone number"):
        s = screen(el("StaticText", label, y=200), el("TextField", "", y=250))
        field = next(e for e in s.elements if e.type == "TextField")
        assert G.is_sensitive_field(field, s), label
    s = screen(el("Button", "Sign off", y=700))
    assert not G.check_tap(by_text(s, "Sign off"), s).ok
