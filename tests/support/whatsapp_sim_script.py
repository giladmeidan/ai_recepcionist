"""`scripts/whatsapp_sim.py` as a module, for the tests of the simulator (T315 step 5).
The script imports `demo_salon` by name, as `scripts/demo_brain.py` does, so the scripts
folder goes on the path first."""

import importlib
import sys
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def load_sim() -> Any:
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    return importlib.import_module("whatsapp_sim")
