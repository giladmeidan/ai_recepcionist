# Security

What is enforced from the start, and where it is defined:

| Control | Defined in | Proven by |
|---|---|---|
| Tenant isolation with RLS | ADR-003, `.claude/rules/database.md` | `tests/tenant-isolation` |
| No service-role key on user requests | ADR-003, architecture invariant 3 | review + tests |
| Model output is validated, never executed directly | ADR-007, `.claude/rules/ai.md` | tool and proposal tests |
| Untrusted content is data, not instructions | architecture invariant 10 | injection eval cases |
| Crawler SSRF protection | product plan, task T207 | SSRF test suite |
| Server-side tool authorization and audit | architecture invariants 9 and 13 | tool tests |
| File type and size limits: checked when an upload starts, and again by the worker, which measures the file and reads its type from the bytes; the signed size alone is not a sure limit | T206, T378, ADR-049 | `test_sources_uploads.py`, `test_extraction.py`, `test_storage_contract.py` |
| An upload is one signed address: one path the server made, one type and size, 10 minutes, never logged, `no-store`; no address for reading | T378, ADR-049 | `test_storage.py`, `test_storage_contract.py`, `test_sources_uploads.py` |
| Two storage keys: the API loads the signing one, the worker the reading one; locally the first only writes and the second only reads and deletes | T378, ADR-049 | `test_storage_contract.py` |
| An uploaded file is parsed in a process of its own: an empty environment and no settings, database or storage code, time and memory limits (no memory limit on macOS), killed on time | T378 | `apps/api/tests/documents/` |
| Request body cap: 256 KB before any parsing, 413 `request_too_large`; only the WhatsApp webhook (3 MB) caps its own; a document's bytes do not pass the API | task T051, `core/body_limit.py` | `apps/api/tests/test_request_limits.py` |
| Error details bounded (50 items of 200 characters) so a hostile body is not echoed back whole | task T051, `core/errors.py` | `apps/api/tests/test_errors.py` |
| Per-account rate limits on Brain writes (120 a minute) and on publish and rollback (20 per 10 minutes), 429 `rate_limited`; keyed by the verified user, never the business | task T051, `core/rate_limit.py` | `test_request_limits.py` (unit), `tests/integration/test_request_limits.py` |
| At most 10 businesses per account, 409 `business_limit_reached`, counted in the caller's own RLS | task T051, `identity/businesses.py` | `tests/integration/test_business_cap.py` |
| At most 50 new sources a business a day: every started upload counts, whatever became of it, and so does a website queued again | task T051, T378, `sources/service.py` | `tests/integration/test_sources_uploads.py` |

**Residual of the rate limits (T051, owner decision Q2):** the counters live in the memory of one API process. A second
process counts alone (N processes allow N times the limit) and a restart forgets. Phase 3 runs one process; before a
second one, the counters move to Postgres or the edge (entry in `tasks/BEFORE_PILOT.md`). The body cap and the details cap
do not have this limit, and the business cap counts rows, so it is exact across processes. **Residual of the business cap (T051 review S1):** it lives
only in the API route. The `authenticated` role still has the column INSERT grant on `businesses` and `business_members`
(policy `created_by = auth.uid()`), and the Data API is off (`supabase/config.jsonc`), so nothing reaches it today. If the
Data API is ever turned on, a signed-in user could insert businesses with their own JWT and skip the cap; the cap would then
have to move into the database (a trigger or a definer function) or the direct grant be removed (BEFORE_PILOT, "Data API").
Per-account model spend is also not limited: 10
businesses add up to 10 times `LLM_PLATFORM_PER_BUSINESS_CEILING_USD` (BEFORE_PILOT).

Deferred to Phase 5 (owner decision, plan review fix 14): MFA enforcement, malware scanning,
PII redaction, backup and restore drills, load tests, legal and privacy review.

Results of each `security-reviewer` milestone pass are added here as `review-phase-N.md`.
