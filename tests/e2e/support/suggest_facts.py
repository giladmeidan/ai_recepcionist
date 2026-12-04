"""Suggests facts for a business of the e2e run, as the person signed in. Test-only.

No route makes a suggestion (T201), so a test that needs some calls `suggest`, the way
`make demo-proposals` does: through the person's own session, with their own access
token. It reads one JSON object from standard input, so the token is in no argument and
no file: `{"token": ..., "business_id": ..., "suggestions": [...]}`, each suggestion as
`proposals.suggest.Suggestion` takes it. `suggestions.ts` runs it. It refuses on
anything but the local stack, as the demo commands do."""

import asyncio
import json
import sys
import uuid
from pathlib import Path
from typing import Any

from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.identity.service import (
    UserContext,
    create_token_verifier,
    user_session_scope,
)
from aibos_api.modules.proposals.suggest import Suggestion, suggest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from demo_salon import refusal


async def run(settings: Settings, asked: dict[str, Any]) -> int:
    verified = await asyncio.to_thread(
        create_token_verifier(settings).verify, asked["token"]
    )
    user = UserContext(user_id=verified.user_id, claims=verified.claims)
    suggestions = [Suggestion(**one) for one in asked["suggestions"]]
    engine = create_engine(settings)
    try:
        async with user_session_scope(create_session_factory(engine), user) as session:
            result = await suggest(
                session, uuid.UUID(asked["business_id"]), suggestions
            )
    finally:
        await engine.dispose()
    return len(result.added)


def main() -> None:
    settings = load_settings()
    refused = refusal(settings)
    if refused is not None:
        sys.exit(f"suggest_facts: {refused}")
    print(asyncio.run(run(settings, json.load(sys.stdin))))


if __name__ == "__main__":
    main()
