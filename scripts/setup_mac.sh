#!/usr/bin/env bash
# One-time Mac setup for the optional Taxfix adapter's phone runner: Xcode check, Appium + XCUITest driver,
# Python env, tests, device discovery. Everything else (demo, advise, ingest, review, intake, estimate,
# package) needs only `pip install -e .`.
set -euo pipefail
cd "$(dirname "$0")/.."

say() { printf '\n== %s\n' "$1"; }

say "Xcode"
if ! xcode-select -p >/dev/null 2>&1; then
  echo "Install Xcode from the App Store, open it once, accept the licence, then re-run."; exit 1
fi
xcodebuild -version
echo "If your iPhone runs an iOS beta, you need the matching Xcode beta (xcode-select -s /Applications/Xcode-beta.app)."

say "Node + Appium"
command -v node >/dev/null || { echo "Install Node.js first:  brew install node"; exit 1; }
command -v appium >/dev/null || npm install -g appium
if ! appium driver list --installed 2>&1 | grep -qi xcuitest; then
  appium driver install xcuitest
fi
appium --version
appium driver doctor xcuitest || echo "(doctor reported optional items; required ones must be green)"

say "Python environment"
python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q --upgrade pip
pip install -q -e '.[dev]'
python -m pytest -q

say "Connected devices (UDID is the value in parentheses)"
xcrun xctrace list devices 2>/dev/null | sed -n '/== Devices ==/,/== Simulators ==/p' || true

[ -f config.yaml ] || python -m steuerkit init

cat <<'EOF'

This sets up the optional Taxfix phone runner. The core of steuerkit (advise, ingest,
review, intake, estimate, package for Mein ELSTER) needs only Python: pip install -e .

Try it offline first (no phone, no Appium, no API key):
  source .venv/bin/activate && python -m steuerkit demo

Next, for the iPhone (Taxfix adapter):
  1. iPhone: connect by USB, tap "Trust", then Settings > Privacy & Security > Developer Mode > On (restart).
  2. Put the UDID above into config.yaml (device.udid), plus your Team ID and a unique wda_bundle_id.
  3. scripts/find_bundle_id.sh <UDID>   # confirm Taxfix's bundle id
  4. In another terminal:  appium
  5. source .venv/bin/activate && python -m steuerkit doctor
  6. Then drive Taxfix one step at a time with:  python scripts/phone.py screen   (see PLAYBOOK.md, "Taxfix adapter")
EOF
