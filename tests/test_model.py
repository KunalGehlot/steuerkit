import pytest
from pydantic import ValidationError

from steuerkit.model import Child, Person, TaxReturn, dump_return, load_return


def single(**kw):
    return TaxReturn.model_validate({"year": 2024, "persons": [{"id": "A"}], **kw})


def test_single_and_joint_need_the_right_persons():
    assert single().filing == "single"
    joint = TaxReturn.model_validate({"year": 2024, "filing": "joint", "persons": [{"id": "A"}, {"id": "B"}]})
    assert [p.name for p in joint.persons] == ["Person A", "Person B"]
    with pytest.raises(ValidationError, match="needs 2 person"):
        TaxReturn.model_validate({"year": 2024, "filing": "joint", "persons": [{"id": "A"}]})
    with pytest.raises(ValidationError, match="listed as A"):
        TaxReturn.model_validate({"year": 2024, "persons": [{"id": "B"}]})


def test_unknown_fields_and_land_codes_are_rejected():
    with pytest.raises(ValidationError):
        single(persons=[{"id": "A", "salary": 1}])
    with pytest.raises(ValidationError, match="Bundesland"):
        single(land="XX")
    assert single(land="by").land == "BY"
    with pytest.raises(ValidationError, match="single filing only"):
        TaxReturn.model_validate({"year": 2024, "filing": "joint", "single_parent": True,
                                  "persons": [{"id": "A"}, {"id": "B"}]})


def test_value_ranges():
    with pytest.raises(ValidationError):
        Person(disability_degree=120)
    with pytest.raises(ValidationError):
        Child(birth_year=2015, kindergeld_months=13)
    with pytest.raises(ValidationError):
        single(persons=[{"id": "A", "employments": [{"tax_class": 7}]}])


def test_yaml_round_trip(tmp_path):
    ret = TaxReturn.model_validate({
        "year": 2025, "filing": "joint", "land": "NW",
        "persons": [{"id": "A", "church_member": True,
                     "employments": [{"employer": "Muster GmbH", "tax_class": 3, "gross_wage": 52000,
                                      "wage_tax": 5100}],
                     "work_expenses": {"commute_days": 180, "commute_km": 23}},
                    {"id": "B", "capital": {"income_with_withholding": 800, "guenstigerpruefung": True}}],
        "children": [{"birth_year": 2019, "childcare_costs": 2400}],
        "household": {"craftsmen_labour": 900},
    })
    path = dump_return(ret, tmp_path / "return.yaml")
    assert "salary" not in path.read_text() and "Muster GmbH" in path.read_text()
    assert load_return(path) == ret
