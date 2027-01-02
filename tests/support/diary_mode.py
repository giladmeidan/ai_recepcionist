"""Which calendar a test's business books in, set straight in the database: for a test
that is about something else. The one way in the app is a switch
(`diary/switch_routes.py`), which needs a team, a list and a press."""

import uuid
from collections.abc import Callable


def set_mode(
    sql: Callable[[str], list[str]], business: uuid.UUID | str, mode: str
) -> None:
    sql(
        "insert into public.diary_settings (business_id, mode) values "
        f"('{business}', '{mode}') on conflict (business_id) do update set "
        "mode = excluded.mode, paused_at = null"
    )
