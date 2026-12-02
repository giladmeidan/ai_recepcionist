"""The committed JSON Schema of the snapshot document, generated from its typed model.

    uv run --locked --all-packages python -m aibos_api.modules.snapshots.json_schema

writes `packages/domain-schemas/snapshot-v1.schema.json`. A unit test fails when the
committed file differs from `render()` and names that command. Other tools (the web app,
the eval datasets) read the file; the model stays the source.

REGENERATING IS NOT A MIGRATION. A snapshot is immutable and is read back through
`SnapshotDocument` for as long as it exists (ADR-005). A change to the model that a
stored v1 document no longer fits is a new `schema_version`, not a regenerate: see
`packages/domain-schemas/snapshot-v1.frozen.json`, which `test_snapshot_document.py`
keeps readable.
"""

import json
from pathlib import Path

from aibos_api.modules.snapshots.document import SnapshotDocument

# .../apps/api/src/aibos_api/modules/snapshots/json_schema.py -> the repository root.
SCHEMA_PATH = (
    Path(__file__).resolve().parents[6]
    / "packages/domain-schemas/snapshot-v1.schema.json"
)
REGENERATE = (
    "uv run --locked --all-packages python -m aibos_api.modules.snapshots.json_schema"
)


def render() -> str:
    schema = SnapshotDocument.model_json_schema()
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    SCHEMA_PATH.write_text(render(), encoding="utf-8")
    print(f"wrote {SCHEMA_PATH}")


if __name__ == "__main__":
    main()
