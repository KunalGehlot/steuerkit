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
    for label in ("Abbrechen", "abbrechen", " ABBRECHEN ", "Später"):
        assert G.check_alert("dismiss", label, text).ok, label
    unlisted = "Jetzt kostenpflichtig abgeben?"  # the alert's buttons could not be read: any cancel term may be named
    for label in ("Abbrechen", " Cancel ", "Später", "Nicht jetzt", "Don't Allow", "Don’t allow"):
        assert G.check_alert("dismiss", label, unlisted).ok, label
    assert G.check_alert("dismiss", "Don't Allow", "Abgeben?  buttons: ['Don’t Allow', 'Abgeben']").ok
    assert not G.check_alert("dismiss", "Abbrechen und abgeben", text).ok   # exact match only


def test_a_named_alert_button_must_be_on_the_alert():
    """A cancel term that is only the start of a button ("Zurück" on "Zurück zur Zahlung") is refused."""
    text = "Erklärung jetzt übermitteln?  buttons: ['Zurück zur Zahlung', 'Übermitteln']"
    v = G.check_alert("dismiss", "Zurück", text)
    assert not v.ok and "no button" in v.reason
    assert not G.check_alert("dismiss", "Cancel", "Mitteilungen erlauben?  buttons: ['Erlauben', 'Nicht erlauben']").ok
    assert G.check_alert("dismiss", "Nicht erlauben", "Mitteilungen erlauben?  buttons: ['Erlauben', 'Nicht erlauben']").ok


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
    # audit gaps: subscriptions, bare payment nouns, "… und zahlen", submission wording, unlock, "… and file"
    "Subscription", "Start subscription", "Payment", "Make a payment", "Zahlung", "Zahlung freigeben",
    "Bestätigen und zahlen", "Prüfen & zahlen", "Steuererklärung abschließen", "Erklärung jetzt übertragen",
    "Ans Finanzamt übertragen", "Jetzt an das Finanzamt schicken", "Abschicken", "Verschicken",
    "Für 39,99 € freischalten", "Jetzt freischalten", "Unlock for €39.99", "Finish and file", "Confirm and file",
    "Review & file", "File", "Plan auswählen", "Wähle deinen Tarif", "Choose plan", "Select a plan", "Get Premium",
    "Premium holen", "Auf Premium upgraden", "Mit Face ID bestätigen", "Touch ID verwenden",
    "Das kann nicht rückgängig gemacht werden", "This cannot be undone",
]
ALLOW = [
    "Weiter", "Zurück", "Ja", "Nein", "Bestätigen", "Confirm", "Speichern", "Save", "Später", "Zahlen prüfen",
    "Unterhaltszahlungen", "Hast du Zahlungen erhalten?", "Payments received", "Krankenkasse", "Zur Krankenkasse",
    "Purchase of work items", "Kauf und Verkauf", "Abgabefrist ansehen", "Musst du Steuer zahlen?",
    "Arbeitsmittel", "„Taxfix“ möchte dir Mitteilungen senden", "“Taxfix” Would Like to Send You Notifications",
    # near misses of the terms added after the audit: these stay allowed
    "Zahlungen erhalten?", "Unterhaltszahlungen", "Abfindungszahlung", "Zahlung vom Arbeitgeber erhalten?",
    "Payment received?", "Did you receive a severance payment?", "Severance payment", "Angaben und Zahlen prüfen",
    "Beiträge zur Haftpflichtversicherung", "Insurance premiums", "Liability insurance premium",
    "Abschluss der Ausbildung", "Ausbildung abgeschlossen?", "Abschnitt abschließen", "Daten aus dem Vorjahr übertragen",
    "Datei auswählen", "Choose file", "Upload file", "Kirchensteuer gezahlt", "Arbeitsplan", "Profile",
    "Weiter für 39,99 €",  # no stop term: refused as a price button instead (test_price_buttons_are_refused)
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
    assert not G.stop_match("Jetzt entsperren")
    g = Guardrails(GuardrailConfig(extra_stop_terms=[r"\bentsperren\b"], extra_sensitive_field_terms=["geheim"],
                                   extra_sensitive_value_patterns=[r"^X-\d{4}$"]))
    assert g.stop_match("Jetzt entsperren") and g.stop_match("Jetzt kostenpflichtig abgeben")
    assert g.is_sensitive_value("X-1234") and g.is_sensitive_value("DE89370400440532013000")
    s = screen(el("StaticText", "Geheimzahl", y=150), el("TextField", "", y=220, name="a"))
    assert g.is_sensitive_field(next(e for e in s.elements if e.is_input), s)
    replaced = Guardrails(GuardrailConfig(stop_terms=[r"\bentsperren\b"]))
    assert replaced.stop_match("Jetzt entsperren") and not replaced.stop_match("Jetzt kostenpflichtig abgeben")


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


# ---------------------------------------------------------------------- audit fixes
STEUER_ID, IBAN_DE = "12345678901", "DE89 3704 0044 0532 0130 00"


def test_identifiers_inside_other_text_are_refused():
    for v in (f"Steuer-ID {STEUER_ID}", f"{STEUER_ID} (meine ID)", "Meine ID: 12 345 678 901.",
              "12_345_678_901", "12\u2014345\u2014678\u2014901", "12\u00a0345\u00a0678\u00a0901", f"{STEUER_ID} 2025",
              f"Konto {IBAN_DE}", f"{IBAN_DE} (Sparkasse)", "DE89\u20133704\u20130044\u20130532\u20130130\u201300",
              "DE89_3704_0044_0532_0130_00", "DE89 - 3704 - 0044 - 0532 - 0130 - 00", "KontoDE89370400440532013000bitte",
              "iban: de89 3704 0044 0532 0130 00 danke", "GB82 WEST 1234 5698 7654 32", "an NL91ABNA0417164300 bitte",
              "FR14 2004 1010 0505 0001 3M02 606", "StNr 2181508150", "StNr 21/815/08150 (FA Musterstadt)", "StNr 12/345/6789",
              "Steuernummer 21 815 08150", "ELSTER 1121081508150", "Mail an max@example.com bitte", "max @ example . com"):
        assert G.is_sensitive_value(v), v


def test_amounts_dates_and_words_inside_text_stay_allowed():
    for v in ("41250,00", "1.234,56", "1.234.567,89", "48.250,50 €", "Zeile 3: 41.250,00 €", "01.02.2025",
              "01.01.2025 - 31.12.2025", "01.01.2025-31.12.2025", "01.01.-31.03.2025", "15.03.2025 1.234,56",
              "1.234,56 - 2.345,67", "220 Tage, 35 km", "220 km", "Fahrten 2024: 220", "LG27 Arbeit Studium",
              "AT12 Arbeitsmittel und Werkzeug", "DE12 Arbeit", "Miete @ Wohnung", "Lohnsteuer 2025 4.512,00 €",
              "123 456 789"):
        assert not G.is_sensitive_value(v), v


def test_iban_checksum():
    from steuerkit.adapters.taxfix.guardrails import find_ibans

    assert find_ibans("GB82 WEST 1234 5698 7654 32") == ["GB82WEST12345698765432"]
    assert find_ibans("GB83 WEST 1234 5698 7654 32") == []                  # wrong check digits
    assert find_ibans("DE00 3704 0044 0532 0130 00") == ["DE00370400440532013000"]  # German shape: even unchecked
    assert find_ibans("LG27 Arbeit Studium") == [] and find_ibans("AT12 Arbeitsmittel und Werkzeug") == []


def test_control_characters_are_never_typed():
    for v in ("663,30\n", "663,30\r", "663\t30", "663,30\ue007", "\ue006", "a\x1bb", "x\U000f0000"):
        v_ = G.check_typed_text(v)
        assert not v_.ok and "control characters" in v_.reason, repr(v)
    for v in ("663,30", "Müller-Lüdenscheidt", "1.234,56 €", "Arbeitszimmer (anteilig)"):
        assert G.check_typed_text(v).ok, v


def _field(*labels, **kw):
    name = kw.pop("name", "answer")
    s = screen(*labels, el("TextField", "", y=kw.pop("y", 180), name=name, **kw))
    return G.is_sensitive_field(next(e for e in s.elements if e.is_input and e.name == name), s)


def test_sensitive_label_as_accessible_other_counts():
    assert _field(el("Other", "Deine Steuer-ID", y=150, h=20))                        # above
    assert _field(el("Other", "IBAN", x=16, y=180, w=60, h=44), x=90, w=280)        # left, same row
    assert not _field(el("Other", "Bruttoarbeitslohn", y=150, h=20))
    assert not _field(el("Button", "Steuer-ID ändern", y=150, h=20))               # a control is not a label


def test_internal_field_name_with_an_identifier_word_counts():
    assert _field(el("StaticText", "Bankverbindung", y=150, h=20), name="field_iban_value")
    assert _field(el("StaticText", "Bankverbindung", y=150, h=20), name="ibanInput")
    assert not _field(el("StaticText", "Betrag", y=150, h=20), name="field_amount_value")


def test_question_further_up_labels_the_field_when_nothing_is_in_between():
    assert _field(el("StaticText", "Deine Steuer-ID", y=100, h=20), y=330)
    assert not _field(el("StaticText", "Deine Steuer-ID", y=100, h=20),
                      el("StaticText", "Notiz", y=200, h=20), y=440)                  # another question between
    assert not _field(el("StaticText", "Deine Steuer-ID", y=100, h=20),
                      el("TextField", "", y=150, name="other"), y=440)                # another field between


CAPTION = el("StaticText", "Jetzt kostenpflichtig abgeben", x=16, y=700, w=300, h=44)


def test_unlabelled_button_next_to_a_stop_label_is_refused():
    for chevron in (el("Button", "", x=320, y=700, w=44, h=44, name=""),
                    el("Button", "", x=320, y=700, w=44, h=44, name="chevron_right"),
                    el("Button", "", x=320, y=700, w=44, h=44, name="icon.next")):
        s = screen(CAPTION, chevron)
        btn = next(e for e in s.elements if e.type == "Button")
        v = G.check_tap(btn, s)
        assert not v.ok and "next to" in v.reason


def test_unlabelled_button_away_from_stop_labels_and_labelled_neighbours_are_allowed():
    s = screen(CAPTION, el("Button", "", x=320, y=300, w=44, h=44, name=""))
    assert G.check_tap(next(e for e in s.elements if e.type == "Button"), s).ok
    s = screen(CAPTION, el("Button", "Weiter", x=320, y=700, w=60, h=44))          # its own text decides
    assert G.check_tap(by_text(s, "Weiter"), s).ok


def test_icon_control_is_refused_by_the_gap_between_frames_not_its_centre():
    def tap(control):
        s = screen(CAPTION, control)
        return G.check_tap(next(e for e in s.elements if e.type == "Button"), s)
    # caption frame: x 16-316, y 700-744
    for refused in (el("Button", "", x=316, y=700, w=74, h=44, name=""),     # wide, touching it on the right
                    el("Button", "", x=0, y=748, w=390, h=60, name=""),      # full-width row directly below
                    el("Button", "", x=16, y=774, w=44, h=44, name=""),      # 30 pt below: still refused
                    el("Button", "›", x=320, y=700, w=44, h=44),             # a chevron glyph is no text
                    el("Button", "…", x=320, y=700, w=44, h=44),
                    el("Button", "→", x=0, y=748, w=390, h=60)):
        v = tap(refused)
        assert not v.ok and "next to" in v.reason, refused
    assert tap(el("Button", "Weiter", x=16, y=752, w=300, h=44)).ok          # labelled, 8 pt below
    assert tap(el("Button", "", x=16, y=456, w=44, h=44, name="")).ok         # unlabelled, 200 pt above
    assert tap(el("Button", "", x=16, y=775, w=44, h=44, name="")).ok         # 31 pt below


def test_new_stop_terms_also_guard_static_text_and_alerts():
    s = screen(el("StaticText", "Steuererklärung abschließen", x=16, y=700, w=300, h=44),
               el("Button", "", x=320, y=700, w=44, h=44, name=""))
    assert not G.check_tap_point(342, 722, s).ok
    assert not G.check_tap(next(e for e in s.elements if e.type == "Button"), s).ok
    assert not G.check_alert("accept", None, "Bist du sicher? Das kann nicht rückgängig gemacht werden.").ok
    assert G.check_alert("dismiss", "Abbrechen", "Bist du sicher? Das kann nicht rückgängig gemacht werden.").ok


def test_price_buttons_are_refused_but_amounts_in_text_are_not():
    for label in ("Weiter für 39,99 €", "Unlock for €39.99", "Jetzt 39,99 EUR", "€ 1.039,00 / Jahr", "Weiter für 39 €",
                  "Continue for €39", "Für nur 39 Euro"):
        s = screen(el("Button", label, y=700))
        assert not G.check_tap(by_text(s, label), s).ok, label
    s = screen(el("Button", "", y=700, h=60, name="", children=el("StaticText", "39,99 €", x=300, y=710, w=60, h=30)))
    assert not G.check_tap(next(e for e in s.elements if e.type == "Button"), s).ok     # the price inside the button
    s = screen(el("StaticText", "Geschätzte Erstattung: 1.234,56 €", y=700, h=20), el("Button", "Weiter", y=725))
    assert G.check_tap(by_text(s, "Weiter"), s).ok and G.check_tap_point(196, 710, s).ok  # plain text: no price button
    s = screen(el("Other", "Bruttoarbeitslohn 41.250,00 €", y=150, h=120,
                  children=el("TextField", "", y=200, name="answer")), el("Button", "Weiter", y=760))
    assert G.check_tap(next(e for e in s.elements if e.is_input), s).ok               # a card showing an amount
    # deliberate trade-off: a tappable row showing an amount with cents is left to the human as well
    s = screen(el("Cell", "Bruttoarbeitslohn 41.250,00 €", y=300))
    assert not G.check_tap(by_text(s, "Bruttoarbeitslohn 41.250,00 €"), s).ok
    s = screen(el("Button", "Mehr als 1.000 €", y=300))                               # no cents: an answer option
    assert G.check_tap(by_text(s, "Mehr als 1.000 €"), s).ok
