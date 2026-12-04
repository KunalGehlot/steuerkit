"""Drive Taxfix on the iPhone one command (or one batch) at a time; see steuerkit/adapters/taxfix/phone.py.

Run without arguments for the command list. Same as: python -m steuerkit.adapters.taxfix.phone ...
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from steuerkit.adapters.taxfix.phone import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
