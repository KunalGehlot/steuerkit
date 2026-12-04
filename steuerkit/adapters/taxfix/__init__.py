"""Taxfix adapter: entry sheet for the Taxfix app and the guarded phone runner (`scripts/phone.py`).

Optional: nothing outside this package depends on it. The phone runner drives the real Taxfix iPhone app through
Appium (`device/ios_appium.py`) or an offline fixture (`device/fixture.py`), one command at a time, behind the
deterministic checks in `guardrails.py`.
"""
