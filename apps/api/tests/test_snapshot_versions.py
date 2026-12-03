"""The version picker's list (T105): which versions it keeps, and what it shows."""

import uuid
from datetime import UTC, datetime, timedelta

from aibos_api.modules.snapshots.service import SnapshotSummary, pick_versions

START = datetime(2026, 1, 1, tzinfo=UTC)


def made(count: int, live: int) -> list[SnapshotSummary]:
    """`count` versions, newest first, version `live` is live."""
    return [
        SnapshotSummary(
            id=uuid.uuid4(),
            version=v,
            schema_version=1,
            content_hash="h" * 64,
            size_chars=10,
            published_by=uuid.uuid4(),
            created_at=START + timedelta(days=v),
            is_live=v == live,
        )
        for v in range(count, 0, -1)
    ]


def test_it_keeps_the_newest_in_order_and_only_three_fields() -> None:
    picked = pick_versions(made(3, live=2))
    assert not picked.truncated
    assert picked.model_dump() == {
        "versions": [
            {"version": 3, "is_live": False, "published_at": START + timedelta(days=3)},
            {"version": 2, "is_live": True, "published_at": START + timedelta(days=2)},
            {"version": 1, "is_live": False, "published_at": START + timedelta(days=1)},
        ],
        "truncated": False,
    }


def test_beyond_the_limit_the_oldest_are_left_out_and_it_says_so() -> None:
    picked = pick_versions(made(7, live=7), limit=3)
    assert [v.version for v in picked.versions] == [7, 6, 5]
    assert picked.truncated


def test_the_live_version_stays_even_when_it_is_older_than_the_limit() -> None:
    picked = pick_versions(made(7, live=1), limit=3)
    assert [(v.version, v.is_live) for v in picked.versions] == [
        (7, False),
        (6, False),
        (5, False),
        (1, True),
    ]
    assert picked.truncated


def test_nothing_published_is_an_empty_list() -> None:
    assert pick_versions([]).model_dump() == {"versions": [], "truncated": False}
