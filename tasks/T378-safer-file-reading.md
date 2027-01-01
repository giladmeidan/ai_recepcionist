---
id: T378
title: Documents go straight to file storage, and a damaged one blocks nobody
group: phase-3
track: full
tags: schema security ui
depends: T206
touches: `modules/sources`, `core/storage*.py`, `app.py`, `aibos_workers/extract.py`, `apps/web/src/sources`, a migration on `knowledge_sources`, `scripts/stack.sh`, `ci-images`, `cloud-setup.sh`, ADR-049
status: verifying
lane: project thread
branch: task/T378-safer-file-reading
pr: 242
done:
waits:
spend:
---
# T378: Documents go straight to file storage, and a damaged one blocks nobody

The repository is public: say what the feature does, never how to build a file that abuses the weakness, in the code, the tests, the pull request and this file.

## Brief, written by `planner` (2027-01-01, from the scope the owner approved)

### Goal
A document goes from the browser straight to private file storage of any vendor that speaks the S3 protocol; no server of ours receives the upload. The worker reads it from there in a limited
process, so a damaged file harms only itself. Another vendor is a change of settings. No exit criterion of Phase 3 needs it: the owner took it early, as the base for production.

### In scope
1. The API checks role, daily limit, name, type and size, writes the source as `uploading` and signs a `PUT` for one path, type and exact size, valid 10 minutes. The browser uploads with progress.
2. The worker checks the stored size, copies to disk in pieces, hashes, and reads in a separate process. A refused file is deleted from storage at once. Only then does the model see text, as today.
3. One `StoragePort` (sign an upload, size, read in pieces, delete), its fake, one S3 adapter. Address, region, bucket and two key pairs come from settings. No vendor's name or own feature in the code.
4. Our own small S3 server in `make up` (Versity S3 Gateway, Apache 2.0), keys made per machine. Supabase's S3 door stays closed (T020), and `supabase/config.jsonc` does not change, so no restart.
5. A migration, which also closes Supabase's old upload policy (originals already there stay, nothing reads them). ADR-049, which replaces ADR-026 decision 5.

### Out of scope
- Step 2 (own yes): deleting a document; cleaning unfinished uploads after 24 hours and files nothing names. Step 3, with hosting: the vendor, its account, keys and cost; a malware scan.
- Opening an original. Reading web pages in a separate process. Another system user or no network for the reading process. A limit per person. Any prompt or model change, or paid run.
- **T379 owns how many jobs run at once.** No pool, lane or gate here; `sources/jobs.py`, `worker.py` and `scripts/start.sh` do not change. Until T379 lands, a customer's message can wait behind a document, as now. Agreed with its thread: up to two readings of two businesses run side by side there (1 GB for both), a process must not outlive a killed worker, and T378's migration is dated after 20270101090001.
- `core/settings.py` and `.env.example` (T373), `Makefile` (T353), and every other code file of T353, T368, T369, T373 and T376. T353 and T379 also edit the lists of job rights: change only entries of your own tables.

### What the common base cannot promise (the ADR keeps this table)
| Limit | At upload | In our code, for every vendor |
|---|---|---|
| Size, type | Signed, but not sure: Garage stored more than the signed size when the request was framed oddly, Versity refused | The worker measures while it reads, stops at 10 MB, and decides the type by the bytes: the only sure limit |
| One write only | Asked for (`If-None-Match: *`); Garage ignored it. After a delete the address works again until it ends | One path, 10 minutes, and a source is read once. What is written later is read by nobody (step 2 cleans it) |
| Who may read; deletion by age | Private bucket; differs by vendor | No address for reading is ever made; our own cleanup (step 2) |

### Who moves a source
| State | Moved by |
|---|---|
| `uploading` | The start route, in one transaction: an advisory lock per business, the cap, the row (type, size, hash empty), the audit event, the signed address |
| `queued` | The "finished" route, compare-and-set from `uploading`, with the job in the same transaction. Sent twice or late: 200 with the source as it is, no second job. Accepted at any age |
| never finished | Nothing stored moves it. After 15 minutes the list shows `failed`, `upload_unfinished` (computed, as `stalled` is). It blocks no other upload |
| `reading` | The worker. First it claims the hash, then stores type, size, counts and pages in one side transaction. A later attempt that finds pages stored neither fetches nor parses |
| `done` | The worker, as today, with the suggestions |
| `failed` | The worker. A `Refusal` code, `duplicate` and `upload_missing` are final at once: mark it, then delete the file. `storage_unavailable` gets the second attempt. A model failure keeps the file |

- **The same bytes:** unique on `(business_id, sha256)` only where `status <> 'failed'`. If a live or done source holds the hash, the new one ends `failed`, `duplicate`. A holder stalled for 15 minutes is marked `timed_out` first, and
  the new one is read. So a failed or stuck document is read again by uploading it again, as a **new** row; `queue_again` stays for websites only.
- **Time:** storage 60 s (connect 3 s, silence 20 s), reading 20 s, then the model's 300 s as today. Two attempts and the 10 s wait are 770 s at most, under the 15 minutes of `stalled`.
- **Restart:** the queue's sweep gives the second attempt. Killed in that one too, it shows `stalled` after 15 minutes (as today) and the same file can be uploaded again. A run that finds a refused source only deletes its file again.
- **The cap** already counts rows made today, so a refused, unfinished or duplicate upload counts. The lock makes 50 exact for simultaneous starts. **`UploadGate` and `ParseGate` go**: the API holds no bytes; the screen still sends one at a time.

### Design (signing, keys, cross-origin rule, digests and the migration were tried on this machine on 2027-01-01; a real browser, CI and a Mac were not)
- **Signing: botocore** (1.45.11, Apache 2.0), imported in one file; 1 ms and no network. Hand-written signing rejected: we would own security code for every vendor. Path-style addresses, `s3v4`, checksums `when_required`, explicit
  keys, nothing from the machine's own vendor configuration. Its blocking calls run in a thread, its loggers stay above DEBUG, and our logs hold an exception's class, never an address.
- **Settings** are a class of their own, `core/storage_settings.py`: `STORAGE_ENDPOINT_URL` (http only on loopback), `STORAGE_REGION`, `STORAGE_BUCKET`, `STORAGE_UPLOAD_KEY_ID|SECRET` (loaded by the API only) and `STORAGE_READ_KEY_ID|SECRET` (the worker
  only, at its first document, as its model port is). Missing: the API answers 503 `unavailable`, the worker fails the source `storage_unavailable`. The webhook listener never loads them.
- **Local server:** container `aibos_storage_<project_id>` on `127.0.0.1:54328`, two named volumes, region `us-east-1` (making the bucket failed with an invented one). Two users and a bucket policy: the API's key could only write, the worker's
  only read and delete. Cross-origin rule: `PUT` from `http://127.0.0.1:*` and `http://localhost:*` with `content-type` and `if-none-match`; it covers both ways the app is opened and the e2e ports, and refused another host.
- **Keys** in `~/.config/aibos/storage-<project_id>.env` (mode 600, made once), masked, written by `put_env_value`. Never on a command line: users, bucket, policy and rule are made with `curl --aws-sigv4`, its config on stdin (tried; CI's image job has no Python).
  `make up` starts ours before the health report and never restarts Supabase for it; `make down` keeps the data.
- **Images by digest, in one list** read by `make up`, CI, the cloud script and the tests: Versity v1.12.0 `versity/versitygw@sha256:6c597c8e9f7aa4ea25ebc1c414349949d1b385a08eac84705e1ec2a876bb8158` (the same digest on `ghcr.io`, tried first, and on
  Docker Hub); Garage v2.1.0 `dxflrs/garage@sha256:4c9b34c113e61358466e83fd6e7d66e6d18657ede14b776eb78a93ee8da7cf6a` (Docker Hub, tests only). Both have arm64. CI's cache saves both; the list is part of the cache key's hash, not its prefix, so this pull request still gets the Supabase images and pulls only the two.
- **The file name decides only the signed type** (`.pdf`, `.docx`, `.txt`, `.csv`, any case; else `file_type_unsupported`); the API returns the headers to send. `XMLHttpRequest`, because `fetch` reports no upload progress. No cookies go to storage.
- **The reading process** is started by the worker with the open file as its input: an unnamed temporary file, so no path, and nothing left after a crash. `python -I`, empty environment, neutral folder, no settings, database or storage import.
  It sets its own limits before reading a byte: processor time a little over 20 s, and on Linux `RLIMIT_AS` 512 MB (macOS enforces none; 285 MB was the most an ordinary file needed). No `ru_maxrss` watch (it starts at the parent's peak), no `preexec_fn`.
  Killed, not asked, at 20 s, on cancel and on stop, and waited for. Its answer is read up to a fixed size and checked by a strict schema. Too long, broken, crashed or out of memory is `file_unreadable`; not started is a fault of ours (second attempt). One log line: reason, exit status, duration. Tests pass a stand-in command to the constructor.
- **The migration** creates the partial unique index (the old name kept), alters `knowledge_sources`: status list with `uploading`; `knowledge_sources_file_check` (type, size, hash and at least one page and character asked of a file only when `done`; a website never
  has them nor `uploading`); drops the full unique constraint; grants `aibos_job` UPDATE of `file_type, size_bytes, sha256`; drops `documents_objects_insert` on `storage.objects`; and grants INSERT of `documents.page_number` (question 1). Run as `postgres` and rolled back: it works. Older code's rows still pass.

### Steps (each ends green, one builder each; merged once, after the last)
1. **Storage part.** `core/storage.py` (port, fake with a clock), new `core/storage_s3.py` and `core/storage_settings.py`, `apps/api/pyproject.toml`, `uv.lock`, `scripts/storage-images.txt`, `tests/support/s3_servers.py`, `tests/integration/test_storage_contract.py`, `apps/api/tests/test_storage.py`. The old `put` stays until step 5.
2. **Local server.** New `scripts/storage.sh`, called by `scripts/stack.sh` (up, status, down); `scripts/ci-images.sh`, `.github/workflows/ci-images.yml`, `scripts/cloud-setup.sh`; `test_stack_script.py`, `test_cloud_setup.py`, `test_ci_workflow.py`. `ci.yml` only if a step needs it.
3. **Migration and API.** `supabase/migrations/*_direct_uploads.sql`; `sources/{router,service,schemas,limits}.py`, `app.py`; new `POST .../sources/uploads` and `.../sources/uploads/{source_id}/finished` beside the old route; contracts; `tests/integration/test_sources_uploads.py`, `test_job_role.py`, `tests/tenant-isolation/`. `security-reviewer` reads this step when ready.
4. **Worker.** `sources/extract.py`, new `sources/intake.py` (measure, copy, hash, claim, store) and `sources/parse_process.py`, `parsing.py`, `aibos_workers/extract.py`, `apps/workers/tests/test_extract_binding.py`, `apps/api/tests/documents/`, `tests/integration/test_extraction.py`, `test_document_cassettes.py`. Sources queued by older code still work.
5. **Web, and the old way out.** `apps/web/src/sources/`, `api/sources.ts`, `setup/view.ts`, `components/{sources-panel,setup-screen,source-bubble}.tsx`, `messages/{he,en}.json`, `tests/e2e/{documents.spec.ts,playwright.config.ts}`, `tests/e2e/support/{chat_api,e2e_worker}.py`. Remove the relay and its route, the API's old route, `put`,
   `SupabaseStorage`, both gates, `UserTokenDep`, the code `upload_in_progress`, the exemption in `core/body_limit.py`, and their tests. A failed row is not "a source" for the setup step's "ממשיכים".
6. **Docs.** ADR-049 (T379 has 047, T380 has 048) and dated notes in ADR-026; new `docs/references/object-storage.md`; `document-parsing.md`, `github-actions.md`; `overview.md`; `docs/security/README.md`; runbooks `upload-documents`, `local-stack`, `cloud-sessions`; `testing.md`; `docs/design/README.md` (as built);
   `BEFORE_PILOT.md` "Uploaded documents": (1) out, (2) becomes step 2, added: web pages read in such a process, and the process as a user with no files and no network.

### Acceptance criteria (the owner's ten, same numbers)
1. In the browser test the file's `PUT` goes to the storage address, and no request to the web app or the API holds it. The old relay and route are 404; both new routes are JSON under the ordinary 256 KB body limit.
2. Another business's member and a stranger get 404, a viewer and an operator 403, signed out 401, on both routes, with no row and no address. The address fails for another path, type, a longer or shorter body, and once expired; its life is 600 s. `GET` and `HEAD` with it, or with no key, fail.
3. Over 10 MB, empty or another type: refused on the screen with no request, and with 413, 422 or 415 by the start route. Put past both, it ends `failed` with its code, the worker having read at most 10 MB and a piece, and the file is gone.
4. `test_storage_contract.py` passes for the fake, Versity and Garage, with only settings changed, and can be pointed at any other server. A test fails on a vendor's name or own API in `apps/*/src`, or botocore outside its one file (one old comment on the WhatsApp tunnel is excepted).
5. Every fixture and refusal case gives the same pages or code through the worker's process as `parse_document` gives directly. The document cassettes replay unchanged, with no new recording.
6. A reading that never ends, and on Linux one that asks for over 512 MB: `failed` with its reason, process gone, file deleted, next document read. Nothing of the file, its name or the process's errors is in a log. "A customer's message is answered meanwhile" is tested by whichever of T378 and T379 lands second.
7. Tested one by one: browser closed before and after the `PUT`; "finished" never, twice, and twice at the same moment; a second write; "finished" with no file; the same bytes again and at the same moment; a worker killed in each phase. One job per source, one set of suggestions, and no source stays `uploading`, `queued` or `reading` in the list for ever.
8. The 51st start of a day is 429 `upload_limit`, whatever became of the 50 (refused, unfinished, duplicate); two starts at the same moment at 49 give one.
9. Planted marker keys are in no page, response, log (at DEBUG too) or environment of the reading process. The API never loads the worker's pair, nor the worker the API's. With the local server, the API's key cannot read or delete and the worker's cannot write.
10. Hebrew and English at 375 and 1280 px: uploading with a percentage (also for a screen reader), connection lost, waiting, being read, ready with counts, each failure in words, unfinished. Screenshots of the main ones in `tasks/evidence/T378/`.

### Tests
Unit: settings, signing, process (criterion 6 skips its memory part by name on macOS), words. Integration: routes, worker with the fake on a throwaway database, contract on two servers the test starts on free ports. Isolation: both routes, the new job columns, the closed policy.
E2E: `make up`'s own server. Wait for conditions, not sleeps. **No test holds a file made to abuse a parser.** Verifier: criteria 1, 3, 6, 7 and 9 under `make start`, watching the process list.

### Review panel
`reviewer` · `security-reviewer` (uploads, keys, grants, hostile files) · `qa-reviewer` (`schema`, `security`; races and restarts) · `ux-reviewer` (`ui`), then `verifier`. Not `eval-engineer`: no prompt, tool or model call changes, and criterion 5 proves it.

### Risks, invariants and what to read first
- Invariants 1, 2, 3, 5 and 10 (`overview.md` section 6): only the API's role check now guards a file, so the path comes from the server alone. A signed address is a secret for 10 minutes: never logged, `Cache-Control: no-store`.
- **Only the general base is built** (owner, 08:54 UTC: "it’s okay for only building base , when we will find the suitable provider we will adjust"): no code, test or setting for one provider. A note for that later choice, from the documentation of Amazon S3 and Cloudflare R2, nothing tried there. Both: signed `PUT` with a signed type, `If-None-Match: *` (412 when the file is there), an address that works until it ends, a cross-origin rule set on the bucket. R2: no form `POST`, region `auto` (`us-east-1` means the same), no custom domain for signed addresses, and **no key that only writes**, so there the API's key could also read. Neither page promises that a signed size is enforced; on R2 one outside test saw other lengths refused and one case cut to the signed size. The worker measures in any case. ADR-049 keeps this, and that some vendors answer 403 for a missing file (shown as `storage_unavailable`). Guarded: another thread reads and merges it.
- Read: ADR-016, 020, 026, 044; `document-parsing.md`; `gotchas.md`; `.claude/rules/`; the `db-migration` skill; `docs/design/README.md` (no artboard draws the upload or its list; keep what is built) and `docs/design-system.md`.

### Questions for the owner
1. **May the worker also write the page numbers of a document's text (INSERT of one column, `documents.page_number`)?** The approved scope says "migration on `knowledge_sources` only", but the API wrote the pages until now and the worker must. *Recommendation: yes.* Steps 1 and 2 start without it.

### Owner approval
Needed: yes (`schema`, `security`). Given on: 2027-01-01, 08:43 UTC, "Yes, build step 1", for the third version's scope and its ten criteria (`tasks/inbox/T378-5-may-step-1-of-the.md`). Question 1: yes, 2027-01-01, 08:54 UTC (`tasks/inbox/T378-6-*`).

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

- Step 1: `StoragePort` (sign, size, read, delete), fake, S3 adapter, settings per key pair, contract on fake, Versity and Garage (13 passed).
- The old `put` protocol is now `RelayStoragePort` until step 5 (`app.py`, `router.py`); `core/logs.py` drops botocore and urllib3 below WARNING.
- Nothing of the machine's AWS configuration is read. Storage tests fail, never skip, without Docker or an image. Not tried: CI, a Mac, an image pull.
- Step 2: `scripts/storage.sh` runs Versity on 127.0.0.1:54328 with per-machine keys, bucket, policy and cross-origin rule made by `curl --aws-sigv4`; a fault is a `files` FAIL that never restarts Supabase. Stack tests 82 passed, CI and cloud tests 78.
- A third (root) key pair stays out of `.env`; curl 7.86 or newer is needed (macOS 13.0 ships 7.84, 14 has 8.1.2); CI keeps the images under a local digest tag, because `docker load` may drop digests. Not tried: macOS, `make down`.
- Step 3: migration `20270101120000_direct_uploads`, `POST .../sources/uploads` (201, `no-store`) and `.../{source_id}/finished` (200); list statuses `uploading` and `upload_unfinished`. Not applied to the shared stack; `flow.py land` calls it Red (drops a policy).
- Outside the brief: 4 lines in the web so the new status compiles, `test_flow.py`'s Red list, `storage_settings.py` reads `ENV_FILE` when called. No audit event for "finished". Once applied, the old upload on the real stack is refused (until step 5).
- Isolation: `rest` 960 passed, `matrix` 1337 passed (1 skip each on `real`); routes, jobs, extraction, job role: 236 passed.
- Step 4: `sources/intake.py` and `sources/parse_process.py`; a source with stored pages needs no storage. A reader that did not start, or was stopped from outside, retries (`internal_error`), so a broken install deletes no file.
- Outside the brief: `service.py` (two names made public), `tests/e2e/support/e2e_worker.py` (passes the storage), new `test_document_intake.py`, two unused ignores of step 3 that failed mypy.
- Step 4 results: `make test` 8424 passed, 2 skipped (web 6117); `integration` 4428 passed, 10 skipped; lint, typecheck, imports green; e2e `documents.spec.ts` 2 passed. Cassettes unchanged.
- Not tried: CI, macOS (no memory limit there; its parent watch ran once, forced, on Linux), a killed worker under `make start`. Tenant isolation not run (no grant, policy or test of it changed).
- Step 5, web: the browser uploads straight to storage (`sources/upload.ts`, kept across page moves, try again, 60 s of silence is a lost connection) through two small route handlers; the relay is gone. 6,174 web tests and `make build` passed.
- Step 5, rest: the old path is gone (route, gates, relay adapter, `StorageRefused`, `upload_in_progress`); its route tests moved, or were dropped as relay-only. Review S1-S4 and S6 fixed; S5 is before the pilot.
- `documents.spec.ts` runs against `make up`'s file server (`chat_api.py` signs for it), screenshots in `tasks/evidence/T378/`; e2e documents, websites, setup, menu-navigation: 26 passed.
- Found, not changed: the tabs of "מוח עסקי" are full loads, so a tab click during an upload asks to leave and, if accepted, ends it; a menu move keeps it.
- Lint, typecheck, imports, contract-check green; `make test` 8406 passed, 2 skipped (web 6174); integration, six groups, 4386 passed, 10 skipped; isolation rest 956 passed.
- Isolation matrix 1335 passed, 1 failed (a removed test's name left in a list), fixed and that check rerun: passed. Not tried: CI, macOS.
- Step 6: ADR-049, `object-storage.md`, the runbooks; `BEFORE_PILOT.md` holds steps 2 and 3. Guarded lines: `testing.md` 367, `gotchas.md` 76, 132, 137.
- Review fix pass, Python (`a843855`..`908d4a8`): C1, C2, C4, C5, C6, S7, S8, S9, Q1-Q6, each test seen to fail first.
- Deviation (C1): botocore only signs; `httpx` sends `HEAD`, `GET`, `DELETE` on the event loop, no threads. Also `clean_text` composes after removing marks, so S8 refuses no honest file.
- Fix-pass results: lint, typecheck, imports, contract-check green; `pytest` (unit) 8497 passed, 2 skipped; integration sources 455, worker 162, rest 2186; isolation 949 and 1338. Not run: macOS, CI.
- Review fix pass, web (`2ae921d`..`e98f180`): U1-U7, C3. Web 6267 passed, lint, typecheck, build green; e2e 32 passed. Left: after Back between tabs the counts can be old until the next move.


---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Security, steps 1 to 3 at 24e8bf3: `security-reviewer` (0 blockers, 0 majors; ready)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| S1 | minor | `app.py`, `storage_settings.py` | A storage setting the library rejects stops the whole API, or raises while signing, instead of 503 on uploads | fixed in 994c146 |
| S2 | minor | `service.py` `finish_upload` | "Finished" writes no audit event, so who started a paid reading is not recorded | fixed in a2a6714 |
| S3 | minor | the brief's first table, the contract test | Garage stored more than the signed size when the request was framed oddly; Versity refused. The worker's measuring is the only sure size limit | fixed in 32ea7b6 |
| S4 | minor | `test_storage_policies.py` | Proves one policy name is gone, not that the bucket has no policy | fixed in f3fa127 |
| S5 | nit | `finish_upload` | Uploads started over many days can all be finished at once: a burst of jobs | before pilot |
| S6 | nit | `service.py` locks | A website and a document added at the same moment at 49 can make 51 | fixed in aa44b25 |

All four below read 3ff60f3, once.

### Code: `reviewer` (0 blockers, 2 majors: changes needed)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| C1 | major | `storage_s3.py` `read`, `_pieces` | Giving up a slow read closes it on the event loop and can stop the whole worker for over a minute | fixed in a843855 |
| C2 | major | criterion 6, ADR-049, the upload runbook | T379 landed first, so the test that a customer is answered during a reading is T378's, and two sentences are out of date | fixed in a88ce6b |
| C3 | minor | `sources/upload.ts` | Stored, but "finished" answers 401: the screen says it was not saved and offers no retry | fixed in b54cb5d |
| C4 | minor | `intake.py`, `extract.py` `fail` | A late refusal of one run can fail a source another run has already stored | fixed in d75cb21 |
| C5 | minor | `test_storage_policies.py` | Tests of the dropped policy are left | fixed in 1e30ff3 |
| C6 | minor | `limits.py` | An old comment on `CONTENT_TYPES` | fixed in 1e30ff3 |

### Security, steps 4 to 6 and the fixes: `security-reviewer` (0 blockers, 0 majors; ready)

S1 to S4 and S6 are confirmed fixed.

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| S7 | minor | `parse_process.py` `_end` | Only the child is killed, and its output is drained with no time limit | fixed in ce8380c |
| S8 | minor | `parse_process.py`, the answer's schema | Accepts text that is not clean and a page count that cannot be | fixed in ce8380c |
| S9 | minor | `parse_process.py` `confine` | The child may write to its input, with no limit on size | fixed in ce8380c |
| S10 | note | `parse_process.py` | The child is the same system user: no wall. In ADR-049 and before the pilot | before pilot |
| S11 | note | the worker | Readings held the single worker: answered by T379, on main | dropped |

### Tests: `qa-reviewer` (0 blockers, 2 majors: changes needed)

A test that fails was found for every criterion except the two majors.

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| Q1 | major | `app.py` | No test of how the real API and the webhook listener load the storage keys | fixed in d303ecc |
| Q2 | major | `test_parse_process.py`, `test_document_intake.py` | No test can fail for the child's errors, or for a name or content in the log of a failure | fixed in 908d4a8 |
| Q3 | minor | both files | The stand-in must start within 1 to 2 s: may be flaky | fixed in 908d4a8 |
| Q4 | minor | `test_parse_process.py` | The "too long" case does not prove the size limit | fixed in 908d4a8 |
| Q5 | minor | `intake.py` `_store` | No test for a source that leaves the queue while its first run works | fixed in 908d4a8 |
| Q6 | minor | `parse_process.py` | No test for the limit on core files | fixed in 908d4a8 |

### Screens: `ux-reviewer` (0 blockers, 2 majors: changes needed)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| U1 | major | `sources-panel.tsx` | A refused file empties the upload card; the reason is only in a row off the screen | fixed in 2ae921d |
| U2 | major | `setup-screen.tsx`, `setup/view.ts` | After "ממשיכים", a lost upload is shown as a source that was read, with no words or retry | fixed in b10060d |
| U3 | minor | `sources-panel.tsx` | Rows not yet read say "0 עמודים" | fixed in f50d983 |
| U4 | minor | `details-overview.tsx` | Tabs and links are full loads and end an upload | fixed in a2fbc4c |
| U5 | minor | `Documents.notFinished` | No next step for an upload that stands still | fixed in f50d983 |
| U6 | minor | `sources-panel.tsx` `nameOf` | A long name breaks the sentence into three lines | fixed in 7ec8e37 |
| U7 | minor | the retry button | "Upload again" although only the last step is sent again | fixed in b54cb5d |
| U8 | note | `messages/he.json` | Doubts about the Hebrew, for the owner (T378-7) | dropped |

### Second look at the fixes, 645a410 to 7ce8737: `security-reviewer` (0 blockers, 0 majors; ready)

Every finding above marked fixed is confirmed.

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| N1 | minor | `storage_s3.py` | A header that a provider may rewrite was part of the signature | fixed in 5f57778 |
| N2 | minor | `sources-panel.tsx`, `setup-screen.tsx` | Signed out in the middle of an upload, the list's reading left for the sign-in page | fixed in 49fdab3 |
| N3 | minor | `brain-facts.tsx` | The facts' section menu still was a full load | fixed in 70e857d |
| N4 | nit | `parsing.py` | Cleaning a very long run of spaces was slow | fixed in 486c6e5 |
| N5 | nit | `extract.py` | The refused file of a source somebody else ended stayed in storage | fixed in 3416af5 |
| N6 | nit | `parse_process.py` | The kill of a group after its leader ended needs a reason in the code | fixed in af3edbd |

---

## Verification — written by `verifier` (full track only)

Verifier, 2027-01-01, commit 7ce8737, cloud machine (Linux), real Chrome, `make start` and then the same API and web with the two worker lanes on the e2e scripted model and fake messaging (no key, no paid call). Lines: `tasks/evidence/T378/verifier-run.txt`.

AC 1: met. Browser upload of `salon_chrome.pdf` under `make start`: `PUT` to `127.0.0.1:54328` (200, 16,991 bytes stored); the web start request 40 bytes, "finished" 0. Old web relay and API route 404. A 300 KB body to the start route through the web app 413; the API's limit on both routes: `test_both_routes_are_json_under_the_ordinary_body_limit` (passed).
AC 2: met. Member of another business and stranger 404, viewer and operator 403, signed out 401, on both routes; rows 3 before and after, no address. Address: 600 s; other path 403, other type 400, longer/shorter 403, `GET`/`HEAD` with it or no key 403, after 616 s 403.
AC 3: met. Screen: 11 MB, empty, `.jpg` refused in Hebrew with no request; start route 413 `file_too_large`, 422 `file_empty`, 415 `file_type_unsupported`. Written past both with the upload key: 11 MB, 0 bytes and JPEG-as-`.pdf` ended `file_too_large`, `file_empty`, `file_is_image`, file gone. Read-at-most bound: `test_a_file_longer_than_storage_said_is_read_no_further_than_the_limit` (passed).
AC 4: met. `test_storage_contract.py` (fake, Versity, Garage) and `test_no_vendor_is_named_and_the_signing_library_has_one_file` passed. An outside server was not pointed at.
AC 5: met. `test_parse_process.py` (parity with `parse_document`) and `test_document_cassettes.py` passed; no recording made.
AC 6: met. A reading frozen by hand: killed at 20.0 s, `file_unreadable`, process and file gone, the next document read. Meanwhile another salon's customer was answered in 5 s. 512 MB: `test_a_reading_that_asks_for_over_512_mb_is_refused` (passed on Linux). No file name or content in any log of the run.
AC 7: met. By hand: browser closed before and after the `PUT` (`uploading`, no job; aged by SQL 16 minutes: "unfinished"); "finished" twice at once and again: one job, 3 suggestions; second write 412; no file: `upload_missing`; same bytes again and at once: one read, the other `duplicate`; background worker killed -9 while reading: no child lives, the customers lane requeued after 33 s, read and `done` once a background worker ran. The other phases: `test_a_worker_killed_*` (passed).
AC 8: met. Salon brought to 49 rows (refused, duplicate, unfinished among them): two starts at once gave 201 and 429 `upload_limit`, the next 429. Also `test_the_51st_start_of_a_day_is_429_whatever_became_of_the_50` (passed).
AC 9: met. Neither secret nor any key id is in the run's logs; the reading process had an empty environment (0 bytes); API key: read and delete 403; worker key: write 403. DEBUG logs and who loads which pair: `test_no_log_holds_the_address_or_a_key_at_debug`, `test_app_storage.py` (passed). As designed, the upload key's id (not its secret) is part of the signed address in the start answer.
AC 10: met. Seen by hand in Hebrew 375 and English 1280: percentage with a named progress bar, connection lost and retry, read with counts, refusals; no sideways scroll. `make e2e E2E_ARGS='--trace off documents.spec.ts'`: 7 passed (waiting, being read, unfinished, each language); the builder's screenshots are in `tasks/evidence/T378/`.

Not tried: macOS, a hosted storage provider, a real screen reader, a real phone, a real network cut (an aborted request stood in), the real model.

Also tried: reload during an upload (the browser asks; after leaving, the row says the upload did not finish); the same file from two tabs at once (one read, one "already uploaded").

CI on 7ce8737 was red for one test that is not of this task: `test_two_customers_who_confirm_one_hour_together_get_one_booking`. Repeated 25 times here, it failed once, and the database named the cause: two bookings of one hour at the same moment deadlock on `booking_claims`. One customer is booked, the other hears "not confirmed" instead of "taken"; nobody is booked twice. This branch changes nothing there; it was reported to the coordinator as a task of its own.

The new limits (storage and drain times, address life, reading memory and processor time, answer size) are constants, by the brief (`core/settings.py` is another task's).


---

## Outcome — written by the orchestrator

- Pull request: #242. Guarded and Red (a policy is dropped): another thread reads it, the Mac applies `20270101120000_direct_uploads` and merges.
- Added to `BEFORE_PILOT.md`: cleaning up files and a delete button (step 2); the provider, a malware scan and a wall around the reading process, with hosting (step 3); S5.
- Docs, rules or skills changed because of what we learned: ADR-049, `docs/references/object-storage.md`, `testing.md`, `gotchas.md`, the upload and cloud runbooks.
