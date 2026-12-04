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
