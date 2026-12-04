#!/usr/bin/env bash
# Print Taxfix's bundle identifier as installed on your iPhone.
# usage: scripts/find_bundle_id.sh <UDID>
set -euo pipefail
UDID="${1:?usage: $0 <UDID from: xcrun xctrace list devices>}"
out="$(xcrun devicectl device info apps --include-all-apps --device "$UDID" 2>&1 || true)"
if echo "$out" | grep -i taxfix; then
  echo
  echo "Put the bundle identifier shown above into config.yaml -> device.bundle_id,"
  echo "then start appium and run: python -m steuerkit doctor"
else
  echo "Taxfix not found. Is the phone unlocked, trusted and in Developer Mode, and is Taxfix installed?"
  echo "$out" | head -20
  exit 1
fi
