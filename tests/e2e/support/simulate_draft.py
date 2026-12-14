"""Gives a business of the e2e run a finished, passing simulation of its draft as it is
now. Test-only (T306 D7).

Publishing needs one (the gate "mandatory scenarios"). The real run is made by the
worker with a model; here, as in the integration tests, the draft is stored by
`store_draft` and the run and its results are written as `postgres`
(`tests/support/publishable.run_on_draft_of`). Takes the business id as its one
argument. It refuses on anything but the local stack, as the demo commands do. The
spec's own part of the simulation (the screen) is tested with a scripted model, not
here."""

import asyncio
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from aibos_api.core.settings import load_settings  # noqa: E402
from demo_salon import refusal  # noqa: E402

from tests.support.publishable import run_on_draft_of  # noqa: E402


def main() -> None:
    settings = load_settings()
    refused = refusal(settings)
    if refused is not None:
        sys.exit(f"simulate_draft: {refused}")
    business = uuid.UUID(sys.argv[1])
    database = settings.engine_url.database
    assert database is not None
    print(asyncio.run(run_on_draft_of(settings, database, business)))


if __name__ == "__main__":
    main()
