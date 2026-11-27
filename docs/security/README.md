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
| File type and size limits | task T206 | upload tests |

Deferred to Phase 5 (owner decision, plan review fix 14): MFA enforcement, malware scanning,
PII redaction, backup and restore drills, load tests, legal and privacy review.

Results of each `security-reviewer` milestone pass are added here as `review-phase-N.md`.
