"""The languages a throwaway salon answers in (T386): with no others named, a salon
answers only in Hebrew, whatever its customer writes."""

import json
from typing import Any

from aibos_api.modules.snapshots.document import (
    SnapshotDocument,
    canonical_text,
    content_hash_of,
)

from tests.support.booking_world import document as salon

WITH_SETTINGS = salon(greeting="שלום").model_dump(mode="json")


def answers_in(target: Any, business: object, *languages: str) -> None:
    """The business's published versions, with these languages in their settings."""
    rows = target.sql(
        "select json_build_array(id, document) from public.snapshots "
        f"where business_id = '{business}'"
    )
    for row in rows:
        snapshot, document = json.loads(row)
        settings = document["preferences"] or WITH_SETTINGS["preferences"]
        document["preferences"] = {**settings, "languages": list(languages)}
        written = canonical_text(
            SnapshotDocument.model_validate(document).model_dump(mode="json")
        )
        # A published version cannot be changed: the same salon, another document.
        target.sql(
            "alter table public.snapshots disable trigger user; "
            f"update public.snapshots set document = $doc${written}$doc$::jsonb, "
            f"content_hash = '{content_hash_of(written)}', "
            f"size_chars = {len(written)} where id = '{snapshot}'; "
            "alter table public.snapshots enable trigger user"
        )
