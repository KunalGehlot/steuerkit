"""Profile loading from config.yaml: YAML dates/ints, unknown keys, older profile.json."""
from __future__ import annotations

import datetime as dt
import json

import pytest
import yaml

from steuerkit.advise.profile import Profile, load_profile, save_profile
from steuerkit.config import Config


def cfg_with(tmp_path, profile) -> Config:
    return Config(base_dir=tmp_path, profile=profile)


def test_unquoted_yaml_dates_and_year_keys_load(tmp_path):
    data = yaml.safe_load("""
profile:
  arrived_in_germany: 2019-10-01
  german_study: {name: MSc, start: 2019-10, end: 2022}
  jobs:
    - {employer: X, type: werkstudent, start: 2020-01-01, end: 2021}
  prior_returns: {2022: none, 2023: filed}
""")
    assert isinstance(data["profile"]["arrived_in_germany"], dt.date)
    prof = load_profile(cfg_with(tmp_path, data["profile"]))
    assert prof.arrived_in_germany == "2019-10-01"
    assert prof.arrival == dt.date(2019, 10, 1)
    assert prof.german_study.end == "2022"
    assert prof.jobs[0].start == "2020-01-01" and prof.jobs[0].end == "2021"
    assert prof.prior_returns == {"2022": "none", "2023": "filed"}


def test_unknown_key_is_a_clear_exit_with_suggestion(tmp_path):
    with pytest.raises(SystemExit) as e:
        load_profile(cfg_with(tmp_path, {"arived_in_germany": "2019-10-01"}))
    msg = str(e.value)
    assert "config.yaml: unknown key profile.arived_in_germany" in msg
    assert "did you mean arrived_in_germany" in msg


def test_older_profile_json_still_loads(tmp_path):
    cfg = cfg_with(tmp_path, {})
    prof = Profile(arrived_in_germany="2020-01-05", home_country="IN", flags={"scholarship": True},
                   prior_returns={"2022": "none"}, answers=[{"q": "x", "a": "y"}], jobs_complete=True)
    save_profile(cfg, prof)
    assert load_profile(cfg).model_dump() == prof.model_dump()
    # a stored file with a stray key names the file, not config.yaml
    p = tmp_path / "work" / "profile.json"
    d = json.loads(p.read_text())
    d["bogus"] = 1
    p.write_text(json.dumps(d))
    with pytest.raises(SystemExit) as e:
        load_profile(cfg)
    assert "profile.json" in str(e.value) and "unknown key bogus" in str(e.value)


def test_unknown_nested_and_empty_keys_are_a_clear_exit(tmp_path):
    cases = [({"first_degree": {"completd": True}},
              "config.yaml: unknown key profile.first_degree.completd (did you mean completed?)"),
             ({"german_study": {"ful_time": None}},
              "config.yaml: unknown key profile.german_study.ful_time (did you mean full_time?)"),
             ({"jobs": [{"employr": "X"}]}, "config.yaml: unknown key profile.jobs.0.employr (did you mean employer?)"),
             ({"arived_in_germany": None},  # empty values are dropped, but only after the key names are checked
              "config.yaml: unknown key profile.arived_in_germany (did you mean arrived_in_germany?)")]
    for profile, msg in cases:
        with pytest.raises(SystemExit) as e:
            load_profile(cfg_with(tmp_path, profile))
        assert msg in str(e.value), profile


def test_saved_profile_with_degrees_and_jobs_round_trips(tmp_path):
    from steuerkit.advise.profile import Degree, Job

    cfg = cfg_with(tmp_path, {})
    prof = Profile(arrived_in_germany="2019-10-01",
                   first_degree=Degree(name="BSc", country="ES", end="2019-06", completed=True),
                   german_study=Degree(name="MSc", institution="Beispiel-Hochschule", start="2019-10", full_time=True),
                   jobs=[Job(employer="X", type="werkstudent", start="2020-01")], jobs_complete=True)
    save_profile(cfg, prof)
    assert load_profile(cfg).model_dump() == prof.model_dump()
    p = tmp_path / "work" / "profile.json"
    d = json.loads(p.read_text())
    d["first_degree"]["bogus"] = 1
    p.write_text(json.dumps(d))
    with pytest.raises(SystemExit) as e:
        load_profile(cfg)
    assert "profile.json: unknown key first_degree.bogus" in str(e.value)
