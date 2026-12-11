"""The committed JSON Schemas of the snapshot document, generated from its typed models.

    uv run --locked --all-packages python -m aibos_api.modules.snapshots.json_schema

writes `packages/domain-schemas/snapshot-v2.schema.json` (what is published now). The
version-1 schema is frozen: it is not written again, and `render(1)` is only what a test
compares it with. A unit test fails when a committed file differs from `render()` and
names that command. Other tools (the web app,
the eval datasets) read the file; the model stays the source.

REGENERATING IS NOT A MIGRATION. A snapshot is immutable and is read back through
`SnapshotDocument` for as long as it exists (ADR-005). A change to the model that a
stored v1 document no longer fits is a new `schema_version`, not a regenerate: see
`packages/domain-schemas/snapshot-v1.frozen.json`, which `test_snapshot_document.py`
keeps readable.
"""

import json
from pathlib import Path

from aibos_api.modules.snapshots.document import (
    SnapshotDocumentV1,
    SnapshotDocumentV2,
)

# .../apps/api/src/aibos_api/modules/snapshots/json_schema.py -> the repository root.
_DIRECTORY = Path(__file__).resolve().parents[6] / "packages/domain-schemas"
SCHEMA_PATHS = {
    1: _DIRECTORY / "snapshot-v1.schema.json",
    2: _DIRECTORY / "snapshot-v2.schema.json",
}
# What is published now.
SCHEMA_PATH = SCHEMA_PATHS[2]
REGENERATE = (
    "uv run --locked --all-packages python -m aibos_api.modules.snapshots.json_schema"
)


def render(version: int = 2) -> str:
    schema = (
        SnapshotDocumentV1 if version == 1 else SnapshotDocumentV2
    ).model_json_schema()
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    SCHEMA_PATH.write_text(render(2), encoding="utf-8")
    print(f"wrote {SCHEMA_PATH}")


if __name__ == "__main__":
    main()
