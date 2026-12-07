import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))

# Read-only bundled files (frontend, example config).
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))

# Writable user data (settings, browser profile, screenshots). Installed apps live in Program Files, which is read-only.
if FROZEN:
    DATA_ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ULTRON-NEXUS"
else:
    DATA_ROOT = RESOURCE_DIR
