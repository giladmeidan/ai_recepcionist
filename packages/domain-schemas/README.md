# domain-schemas

Shared JSON schemas and domain definitions (Business Brain, tools, workflows).

| File | Source | Regenerate |
|---|---|---|
| `demo-salon.he.json` | The Hebrew demo salon "מספרת דנה" (T101): the rows `make demo-salon` writes, as the Brain's own `*Data` models take them, and the one price `make demo-versions` raises. Contact details are fictional (`.example` addresses, phone `03-000-0000`). The three 2027 dates were checked against Hebcal on 2026-12-02: erev Pesach Wed 2027-04-21, Pesach Thu 2027-04-22, Yom Kippur Mon 2027-10-11. One policy topic (`refunds`) and one price (`תוספות שיער`) are missing on purpose, so the receptionist has something it does not know. | Edit by hand; `apps/api/tests/test_demo_salon.py` checks it. |
| `demo-suggestions.he.json` | The 12 sample suggested facts of `make demo-proposals` (T201), as if read from a sample website (`salon-dana.example`) and a price list: what `suggest` takes, with the case each one stands for. Mostly new facts for the demo salon, one replaced price and two sources that differ. It leaves alone the facts the demo guide and the evals use. The dated day (2027-10-10, erev Yom Kippur) is the day before the salon's own Yom Kippur. | Edit by hand; `apps/api/tests/test_demo_suggestions.py` checks it against the demo salon. |
| `snapshot-v1.schema.json` | The typed document of a published snapshot, `aibos_api.modules.snapshots.document.SnapshotDocument` (T101). The model is the source; a unit test fails when the file is stale. | `uv run --locked --all-packages python -m aibos_api.modules.snapshots.json_schema` |
| `snapshot-v1.frozen.json` | One small published v1 document with its SHA-256 and size, written once and never regenerated. It stands for the snapshots already stored: today's code must still parse it, hash it to the same value and read it back. A change to the document's shape that breaks it needs a new `schema_version`, not an edit of this file (ADR-005). | Never. |
