# ADR-026: Uploaded documents: Storage with the caller's token, an enqueue from a user route, the job's first writes

## Status

Accepted, 6 December 2026 (approved with the T206 brief, decisions 1 to 4; the owner's yes of 2026-12-06 to the job
role's grants, with the residual accepted until T043, and to the two PDF libraries below). Builds on ADR-016 and
ADR-018 (the queue), ADR-020 (the job principal), ADR-024 and ADR-025 (suggestions). Dated notes in ADR-018, 020
and 024 point here; no Decision text of them is edited.

## Context

The owner uploads business documents (PDF, DOCX, TXT, CSV with a text layer) and finds suggestions with the file,
the page and the quoted words (product plan KA-3 to KA-5). That needs four things no earlier task had: the original
kept in Storage (KA-4), a user route that enqueues a job (ADR-018 decision 8 left it open), a job that survives a
rolled-back attempt with its cost row and its progress visible (invariant 12), and a job that writes (ADR-020
decision 6: the first write grant gives its residual real reach). Reading Hebrew out of PDFs also needed two libraries.

## Decision

1. **Enqueue from a user route.** In the user's own transaction, after `require_role`, the transaction-local role
   goes to the session user (the API login, `aibos_api`) for the one enqueue and straight back to `authenticated`
   (`core/jobs/user.py`). Rejected: EXECUTE on the queue function for `authenticated` with a membership check inside
   (it changes a pinned function and opens the queue's schema to every signed-in user). A `JobQueueUnavailable`
   (now defined in `core/jobs/port.py`) answers 503 `unavailable`, with nothing kept (T091).
2. **Side transactions for a job.** `JobContext` gains short transactions under the same role, business, marker and
   end check, for `reading`, `failed` and each `llm_calls` row, so a rolled-back attempt keeps its cost row and the
   screen sees progress. Model calls run while the handler's own transaction is idle; `suggest`, `done` and the counts
   come last. Two attempts, 300 s each. Rejected: the cost row in the handler's transaction (lost on rollback).
   (Built with the extraction, step 3.)
3. **A job's audit actor is NULL**, allowed only because the job's insert policy does not ask for one: a user's
   insert policy still demands `actor_user_id = auth.uid()`. The two defaults that name `auth.uid()` on
   `audit_events.actor_user_id` and `proposals.created_by` are the function's body written with `pg_catalog` names,
   because a default is run with the inserting role's rights and the job role cannot be given USAGE on Supabase's
   schema `auth`. Events: `knowledge_source.added`, `.queued_again` (a person), `.read`, `.failed` (the job).
4. **The job's grants are exactly the owner's question 1, nothing more:** SELECT on `knowledge_sources`,
   `documents`, the seven Brain tables and `proposals`; UPDATE of status, failure, counts and times on
   `knowledge_sources`; INSERT into `proposals` (named columns: no `status`, `created_by`, `decided_by`, `before` or
   `after`, so a row is `proposed` with no person, and `owner` as a source is refused by the table's own checks) and
   UPDATE of `status` and `decided_at` (only `superseded` passes `proposals_decider_check`); INSERT into `llm_calls`
   and `audit_events` (the columns a user inserts). Every job policy keeps ADR-020 decision 2's one shape. The
   residual (ADR-020 decision 6) is now a write: code on an `aibos_api` connection can `SET ROLE aibos_job`, name a
   business and its marker, and write these rows for it. Owner accepted it until T043 (the worker's own login).
5. **Originals** are in the private bucket `documents`, `<business id>/<source id>`, written through `StoragePort`
   (`core/storage.py`) WITH THE CALLER'S OWN verified token, never a key of the stack (the adapter refuses a token
   whose role is not `authenticated`). Policies on `storage.objects` (migration `documents_storage`): insert by an
   owner or administrator of the business named by the first path segment, read by its members, nothing else (no
   update, no delete, so no overwrite). Storage is reachable through the gateway, so the policy repeats the API's
   role check. A user can still write any `<uuid>/<uuid>` of their own folder directly: the object is then an orphan
   nothing reads (KA-9).
6. **Dependencies (owner, 2026-12-06).** `pypdf[crypto]` 7.2.0 (BSD-3-Clause) opens a PDF (password, page count);
   `pdfminer.six` 20260107 (MIT) reads its text; `python-bidi` 0.6.12 (LGPL-3.0-or-later) puts a Hebrew line back in
   reading order, because no producer's PDF read right with either reader alone; `python-docx` 1.2.0 (MIT) with
   `lxml` 6.2.1 (BSD-3-Clause) reads DOCX; `httpx` is declared for the Storage adapter. `python-bidi` is used as an
   unmodified library on the server only and is never shipped to a browser or in a distributed binary, so the LGPL
   asks nothing of us beyond keeping it replaceable (a pinned PyPI package). Facts: `docs/references/document-parsing.md`.

## Consequences

Good: a user route can queue work with one rule; no key of the stack is in the API; a stranger or a viewer cannot
write an original even through the gateway; a job can say what it did and what it cost.

Bad: the job role can write in any business for code that can `SET ROLE` (decision 4), until T043. The upload reads the
file in the API process, off the event loop, up to 20 s; a thread cannot be killed (a separate process is
BEFORE_PILOT). A Storage object whose transaction then fails stays orphaned. Two `auth.uid()` defaults are copies of the
function's text. The first upload route takes the file as the raw request body (no multipart library is declared).

## Alternatives considered

- **Service key for Storage.** Breaks invariant 3. **The bytes in a Postgres table.** KA-4 and §11 say Storage; moving
  later is a data copy. **pypdf alone or pdfminer.six alone for Hebrew.** Wrong order on every producer tried.
- **Grant `usage` on `auth` to the job role.** Not possible: the schema is Supabase's.

## Revisit when

T043 gives the worker its own login (decision 4's residual closes); a signed address for opening an original is built
(KA-9); the first multi-megabyte parse is seen to hold a thread too long; or python-bidi is replaced by a library with
the same result.
