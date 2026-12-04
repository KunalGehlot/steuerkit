"""Field catalog for an employee's German income tax return, grouped by the sections of the German return
(the names match what Mein ELSTER, Taxfix and similar software ask).

The catalog only names *what* to capture. It deliberately holds no tax rules (rates, caps,
flat amounts): the estimate and your filing software apply the law; ingest only supplies facts from your documents.
"""
from __future__ import annotations

CATEGORIES: dict[str, str] = {
    "personal": "Persönliche Angaben",
    "employment": "Arbeitsverhältnis / Lohnsteuerbescheinigung",
    "work_expenses": "Werbungskosten",
    "special_expenses": "Sonderausgaben",
    "insurance_pension": "Versicherungen & Altersvorsorge",
    "household_services": "Haushaltsnahe Dienstleistungen & Handwerker (§35a)",
    "extraordinary_costs": "Außergewöhnliche Belastungen",
    "capital_income": "Kapitalerträge (Anlage KAP)",
    "other_income": "Lohnersatzleistungen & sonstige Einkünfte",
    "study_costs": "Studienkosten Zweitstudium (Werbungskosten, Verlustvortrag)",
    "support_abroad": "Unterhalt an bedürftige Angehörige (§33a)",
    "foreign": "Ausländische Einkünfte (Progressionsvorbehalt / Anrechnung)",
    "other": "Sonstiges",
}

# field key -> (category, label, unit)
FIELDS: dict[str, tuple[str, str, str]] = {
    # personal
    "full_name": ("personal", "Name", "text"),
    "birth_date": ("personal", "Geburtsdatum", "date"),
    "address": ("personal", "Anschrift", "text"),
    "tax_id": ("personal", "Steuer-ID (IdNr)", "text"),
    "tax_number": ("personal", "Steuernummer", "text"),
    "marital_status": ("personal", "Familienstand", "text"),
    "tax_class": ("personal", "Steuerklasse", "text"),
    # employment (one set per Lohnsteuerbescheinigung; use period + notes for the employer)
    "employer_name": ("employment", "Arbeitgeber", "text"),
    "employment_period": ("employment", "Beschäftigungszeitraum", "text"),
    "gross_wage": ("employment", "Bruttoarbeitslohn", "EUR"),
    "income_tax_withheld": ("employment", "Einbehaltene Lohnsteuer", "EUR"),
    "soli_withheld": ("employment", "Einbehaltener Solidaritätszuschlag", "EUR"),
    "church_tax_withheld": ("employment", "Einbehaltene Kirchensteuer", "EUR"),
    "wage_replacement_benefits": ("employment", "Kurzarbeitergeld/Lohnersatz laut LStB", "EUR"),
    "tax_free_commute_benefit": ("employment", "Steuerfreie AG-Leistungen für Fahrten (Jobticket)", "EUR"),
    "flat_taxed_commute_benefit": ("employment", "Pauschal besteuerte AG-Leistungen für Fahrten", "EUR"),
    "tax_free_meal_allowance": ("employment", "Steuerfreie Verpflegungszuschüsse", "EUR"),
    "pension_insurance_employer": ("employment", "Rentenversicherung Arbeitgeberanteil", "EUR"),
    "pension_insurance_employee": ("employment", "Rentenversicherung Arbeitnehmeranteil", "EUR"),
    "health_insurance_employee": ("employment", "Krankenversicherung Arbeitnehmeranteil", "EUR"),
    "care_insurance_employee": ("employment", "Pflegeversicherung Arbeitnehmeranteil", "EUR"),
    "unemployment_insurance_employee": ("employment", "Arbeitslosenversicherung Arbeitnehmeranteil", "EUR"),
    # work expenses
    "commute_distance_km": ("work_expenses", "Entfernung Wohnung–erste Tätigkeitsstätte (einfach)", "km"),
    "office_days": ("work_expenses", "Arbeitstage im Büro", "days"),
    "home_office_days": ("work_expenses", "Tage im Homeoffice", "days"),
    "public_transport_costs": ("work_expenses", "Kosten ÖPNV / Deutschlandticket", "EUR"),
    "work_equipment": ("work_expenses", "Arbeitsmittel (Laptop, Monitor, Stuhl …)", "EUR"),
    "training_costs": ("work_expenses", "Fortbildung / Zertifizierung / Prüfungsgebühr", "EUR"),
    "professional_literature": ("work_expenses", "Fachliteratur", "EUR"),
    "union_fees": ("work_expenses", "Gewerkschaft / Berufsverband", "EUR"),
    "application_costs": ("work_expenses", "Bewerbungskosten", "EUR"),
    "job_moving_costs": ("work_expenses", "Umzugskosten (beruflich)", "EUR"),
    "phone_internet_costs": ("work_expenses", "Telefon- und Internetkosten", "EUR"),
    "business_travel_costs": ("work_expenses", "Reisekosten (Dienstreisen)", "EUR"),
    "tax_software_costs": ("work_expenses", "Steuersoftware / Steuerberatung", "EUR"),
    # special expenses
    "donation": ("special_expenses", "Spende", "EUR"),
    "church_tax_paid_extra": ("special_expenses", "Gezahlte Kirchensteuer außerhalb LStB", "EUR"),
    "childcare_costs": ("special_expenses", "Kinderbetreuungskosten", "EUR"),
    "own_education_costs": ("special_expenses", "Erstausbildung / Erststudium", "EUR"),
    # insurance & pension
    "liability_insurance": ("insurance_pension", "Haftpflichtversicherung", "EUR"),
    "disability_insurance": ("insurance_pension", "Berufsunfähigkeitsversicherung", "EUR"),
    "accident_insurance": ("insurance_pension", "Unfallversicherung", "EUR"),
    "life_insurance": ("insurance_pension", "Risikolebensversicherung", "EUR"),
    "additional_health_insurance": ("insurance_pension", "Zusatz-/private Krankenversicherung", "EUR"),
    "private_pension": ("insurance_pension", "Riester / Rürup / Basisrente", "EUR"),
    # household services
    "craftsman_labour_costs": ("household_services", "Handwerkerleistungen (Arbeitskosten)", "EUR"),
    "household_services_costs": ("household_services", "Haushaltsnahe Dienstleistungen", "EUR"),
    # extraordinary
    "medical_costs": ("extraordinary_costs", "Krankheitskosten (selbst getragen)", "EUR"),
    "care_costs": ("extraordinary_costs", "Pflegekosten", "EUR"),
    # capital income (Jahressteuerbescheinigung)
    "broker_name": ("capital_income", "Bank / Broker", "text"),
    "capital_income_total": ("capital_income", "Kapitalerträge", "EUR"),
    "capital_gains_tax_withheld": ("capital_income", "Einbehaltene Kapitalertragsteuer", "EUR"),
    "soli_on_capital": ("capital_income", "Soli auf Kapitalerträge", "EUR"),
    "church_tax_on_capital": ("capital_income", "Kirchensteuer auf Kapitalerträge", "EUR"),
    "saver_allowance_used": ("capital_income", "In Anspruch genommener Sparer-Pauschbetrag", "EUR"),
    "capital_losses": ("capital_income", "Verluste (Aktien / sonstige)", "EUR"),
    "foreign_withholding_tax": ("capital_income", "Anrechenbare ausländische Quellensteuer", "EUR"),
    # other income
    "unemployment_benefit": ("other_income", "Arbeitslosengeld", "EUR"),
    "parental_allowance": ("other_income", "Elterngeld", "EUR"),
    "sick_pay": ("other_income", "Krankengeld", "EUR"),
    "scholarship": ("other_income", "Stipendium (steuerfrei; mindert die damit bezahlten Kosten)", "EUR"),
    # second degree (master's after a completed first degree)
    "study_tuition": ("study_costs", "Studiengebühren / Semesterbeitrag", "EUR"),
    "study_materials": ("study_costs", "Laptop, Bücher, Lernmittel, Druck (Studium)", "EUR"),
    "study_travel": ("study_costs", "Fahrten zur Hochschule / Exkursionen", "EUR"),
    "study_relocation": ("study_costs", "Umzug zum Studienort", "EUR"),
    "study_loan_interest": ("study_costs", "Zinsen und Gebühren Studienkredit (nicht Tilgung)", "EUR"),
    "study_application_fees": ("study_costs", "Bewerbungsgebühren Studium (uni-assist, APS)", "EUR"),
    "study_home_days": ("study_costs", "Lerntage zu Hause", "days"),
    "visa_residence_fees": ("study_costs", "Visum / Aufenthaltstitel (strittig)", "EUR"),
    "blocked_account_fees": ("study_costs", "Sperrkonto-Gebühren (strittig)", "EUR"),
    "degree_recognition_costs": ("work_expenses", "Zeugnisbewertung, Übersetzungen, Beglaubigungen", "EUR"),
    # support for relatives
    "support_relatives_abroad": ("support_abroad", "Unterhalt an bedürftige Angehörige im Ausland", "EUR"),
    # foreign income
    "foreign_employment_income": ("foreign", "Ausländische Einkünfte vor dem Zuzug", "EUR"),
    "foreign_capital_income": ("foreign", "Ausländische Kapitalerträge (z. B. Festgeldzinsen)", "EUR"),
    "foreign_tax_withheld": ("foreign", "Ausländische Quellensteuer", "EUR"),
}

CATEGORY_KEYS = list(CATEGORIES)


def catalog_text() -> str:
    lines = []
    for cat, cat_label in CATEGORIES.items():
        fields = [f"{k} ({lbl}, {unit})" for k, (c, lbl, unit) in FIELDS.items() if c == cat]
        if fields:
            lines.append(f"- {cat} — {cat_label}: " + "; ".join(fields))
        else:
            lines.append(f"- {cat} — {cat_label}")
    return "\n".join(lines)


def default_label(field: str) -> str:
    return FIELDS.get(field, ("other", field, "text"))[1]


def default_unit(field: str) -> str | None:
    return FIELDS.get(field, ("other", field, None))[2]


def default_category(field: str) -> str:
    return FIELDS.get(field, ("other", field, None))[0]
