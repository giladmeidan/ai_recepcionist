# domain-schemas

Shared JSON schemas and domain definitions (Business Brain, tools, workflows).

| File | Source | Regenerate |
|---|---|---|
| `snapshot-v1.schema.json` | The typed document of a published snapshot, `aibos_api.modules.snapshots.document.SnapshotDocument` (T101). The model is the source; a unit test fails when the file is stale. | `uv run --locked --all-packages python -m aibos_api.modules.snapshots.json_schema` |
