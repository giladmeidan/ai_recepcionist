"""The local stack this checkout uses, for the tests (T391): `scripts/stacks.py`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from stacks import MAIN, chosen, db_container, db_port, project_id

__all__ = ["MAIN", "chosen", "db_container", "db_port", "project_id"]
