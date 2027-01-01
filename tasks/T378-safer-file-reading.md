---
id: T378
title: A damaged file can no longer block uploads for everyone
group: phase-3
track: full
tags: security
depends: T206
touches: `apps/api/src/aibos_api/modules/sources` (parsing, limits, gate, router, one new file), `apps/api/tests/documents`, `tests/integration/test_sources_routes.py`, ADR-026 and three other docs
status: planned
lane: project thread
branch: task/T378-safer-file-reading
pr:
done:
waits:
spend:
---
# T378: A damaged file can no longer block uploads

The repository is public: say what the feature does, never how to build a file that abuses the weakness, in the code, the tests, the pull request and this file.

## Brief (written by `planner`)

### Goal
A damaged or hostile file costs at most 20 seconds of one of the two reading places, then the place is free again, so it can no longer stop uploads for every business until a restart.
No exit criterion of Phase 3 needs it: the owner took it early from `BEFORE_PILOT.md` ("Uploaded documents", item 1). Owners of normal files see no difference.

### Today
`ParseGate` reads files in two threads of the API. A thread cannot be stopped: the request gives up after 20 s, the thread goes on and keeps its place. Two such files and every upload
answers 503. Nothing limits the memory of a reading either, and it is the API's own memory.

### In scope
1. **Each upload is read in a short-lived process of its own**, which the API stops (kill, not a polite request) at 20 s, when the request is cancelled and when the app stops. The place is given
   back when the process is gone, never before. The 20 s include the process's start. As today: two at a time, 503 `unavailable` at once when both are taken, no queue.
2. **Limits the process puts on itself before it reads a byte:** processor time a little over 20 s, so that none lives on if the API itself is killed; and on Linux 512 MB of memory
   (`RLIMIT_AS`). If either cannot be set there, it reads nothing and the upload is 503.
3. **The process is given nothing it does not need:** an empty environment, no open connection or file of the API, a neutral working folder, and no import of settings, database or Storage code.
4. **The API trusts nothing it sends back:** the answer is read up to a fixed size and checked against a strict schema (a known type, or a known refusal code; pages numbered from 1; at most
   `MAX_CHARACTERS` in all). Anything else, a crash or no answer is `file_unreadable`. A process that could not be started is the server's fault, not the file's: 503 `unavailable`.
5. **One log line for each reading stopped or broken:** the reason as a code, the exit status and the duration. Never a name, a word of the file, a path or the process's own error output.
6. **If the owner says yes to question 1:** one upload in flight per account as well as per business, with the same 429 `upload_in_progress`.
7. Docs: a dated note in ADR-026 (decision 6 and "Bad"; its Decision text stays), `docs/references/document-parsing.md` (its last line on threads), `docs/runbooks/upload-documents.md`, and
   `BEFORE_PILOT.md`: "Uploaded documents" item (1) comes out, the two entries below go in.

### Out of scope
- **Website reading.** The worker reads HTML in a thread too (`crawl.py`, `read_html`), with no stop for one page. It is not an upload, runs outside the API and blocks no upload: proposed as an entry.
  The worker's document job parses no file; it reads the stored text.
- **A full sandbox.** The process runs as the same system user, so it could still open files on the machine or the network if a file took control of it. Belongs with hosting: proposed as an entry.
- A memory limit on macOS (question 2). More places, waiting in a queue, a warm pool of processes.
- Storage sweep and quota, serving or deleting originals (the other items of that entry).
- No migration, grant, model call, dependency, setting, environment variable, refusal code, Hebrew or English text. No change to what is read from a file, or to the reading code itself.
- Nothing in `core/settings.py` or any file of T353, T368, T369, T373, T376, except shared docs and generated contracts.

### Facts measured for this brief (Linux, 2027-01-01)
- Start and imports 0.13 to 0.6 s, the price each upload now pays. A reading peaks at 75 to 85 MB for the fixtures, a 30-page PDF of 60,000 characters and a 9.5 MB Word file with a picture;
  at 147 MB for a Word file of 5 MB markup and 285 MB for 15 MB. One of 45 MB needs 698 MB, so 512 MB refuses it: the one known file read today and refused after, and no ordinary one.
- **Do not watch memory with `ru_maxrss`:** on Linux a new process starts with its parent's peak (measured: 711 MB at once under a 700 MB parent), so it would stop good files. A watching thread inside
  the process is also held up by the very work it watches. So: the kernel's limit, on Linux, and no self-watch. macOS does not enforce it, and setting it there may itself fail (builder: check the platform).

### Steps (each ends green)
1. The process, the gate and `read_document`, with the unit tests. `parse_document` stays pure and is what the process calls.
2. The routes: full, freed, could not start; question 1 if yes.
3. Docs.

### Acceptance criteria
1. Every fixture in `tests/fixtures/documents` and every refusal case of `test_parsing.py` gives the same result through `read_document` as `parse_document` gives directly, page for page, code for code.
2. A reading that never ends is `file_unreadable` at the time limit; its process no longer exists when the answer is given, and the place is free: the next good file is read.
3. Through the route: two endless readings take both places, a third upload gets 503 `unavailable` in under 2 s, and a list request still answers 200. After the limit both are 422 `file_unreadable`, a
   good file is 201, and nothing of the two is in the database, Storage or the queue.
4. Cancelled at any moment, also while the process is starting, a reading leaves no process and no taken place. The same when the running app is stopped with Ctrl-C during one.
5. On Linux, a reading that asks for more than 512 MB is `file_unreadable`, the API process does not grow with it, and the next file is read.
6. A process left alone uses no more than its processor-time limit, then ends by itself.
7. A secret planted in the API's environment is not visible in the process; it holds no file descriptor of the API beyond its own three; settings, database and Storage modules are not loaded in it.
8. An answer that is too long, not valid, of an unknown type or code, with wrong page numbers or too much text, or cut off by a crash, is `file_unreadable`. Too long is stopped while
   reading, not after. None is a 500, and none leaves a process.
9. A process that cannot be started is 503 `unavailable`, and the place is given back.
10. The logs of criteria 2 and 8 hold the reason, and those of 2, 5 and 8 no marker text planted in the file, its name or the process's error output. (Out of memory may look like any unreadable file.)
11. Wrong user (404), viewer (403), empty file, the same bytes again and the daily cap answer as today, and start no process where none was needed: the existing tests pass with their assertions unchanged.
12. *(question 1)* One account with two businesses: a second upload while the first is read is 429 `upload_in_progress` with `Retry-After`; another account is not held by it; the slot is freed on every outcome.
13. `make lint typecheck imports test contract-check` and the `sources` integration group pass; `git diff --stat` shows no migration, lockfile, `pyproject.toml`, `scripts/` or settings change.

### Files likely touched
- `apps/api/src/aibos_api/modules/sources/parsing.py` (gate, `read_document`), `limits.py`, `router.py` (could not start, docstring), one new small file there for the process's entry
- `apps/api/tests/documents/test_parsing.py`, a new `test_parse_process.py` beside it, `tests/integration/test_sources_routes.py`
- Question 1 only: `sources/gate.py`, `router.py`, and `packages/api-contracts` (regenerated: the 429's description)
- `docs/decisions/ADR-026-uploaded-documents.md`, `docs/references/document-parsing.md`, `docs/runbooks/upload-documents.md`, `tasks/BEFORE_PILOT.md`

### Tests
- Unit (criteria 1, 2, 4 to 10) and integration (3, 9, 11, 12). Monkeypatching `parse_document` no longer reaches another process, so the gate is given the command it runs and a test gives it a small
  stand-in (sleeps, asks for memory, prints nonsense, reports its environment). It is a constructor argument, never a setting. **No test holds a file made to abuse a parser.**
- The two tests that patch `parse_document` today are rewritten on that, keeping what they assert. The pool test uses one owner for three businesses: with question 1 it needs three owners.
- Criterion 5 skips by name on macOS, with the reason. Wait for a condition, not a fixed sleep; give short limits to the gate, and do not wait 20 s.
- Verifier: criteria 3 and 4 on a real `uvicorn` process with the stand-in, watching the process list.

### Review panel
- `reviewer`: always. `security-reviewer`: uploads, and a new boundary between a hostile file and the API. `qa-reviewer`: tagged `security`; process tests can pass without proving, or be flaky.

### Risks, invariants and what to read first
- Invariants: files are data, never instructions; no content in logs; every refusal stores nothing. Hidden-text rules of `parsing.py` must come through unchanged.
- Risks: a full pipe on both sides can hang (write and read at the same time); a killed process must be waited for, or it stays as a zombie; the place must be given back exactly once on every path; the
  gate outlives one event loop in tests, so its count must not be tied to one; no `preexec_fn` in a program with threads. Closing the browser does not cancel the request: the reading ends by itself or at 20 s.
- Simpler, rejected: a pool of reused processes (`ProcessPoolExecutor`): one stuck worker cannot be stopped alone, and a file could affect the next one. Keeping threads with a restart when stuck: drops everyone's requests.
- Read: ADR-026; `docs/references/document-parsing.md`; `.claude/rules/api.md`; `docs/process/testing.md`; [asyncio subprocesses](https://docs.python.org/3.12/library/asyncio-subprocess.html).

### Questions for the owner
1. **One upload at a time per person, not only per business?** Refused files do not count in the 50 a day, so one account with two businesses could send such files again and again and keep both places
   taken most of the time. *Recommendation: yes.* One account then holds at most one place. It needs no new text: "מסמך אחר בהעלאה כרגע. אפשר לנסות שוב בעוד כמה שניות." fits. The price: an owner with two salons
   uploads to one at a time. It does not stop somebody who opens two accounts; that stays for before the pilot. Work starts without the answer.
2. **No memory limit on your Mac?** macOS does not enforce it. The 20 s limit works there; the memory limit works and is tested on Linux (GitHub's checks and a future server). *Recommendation: accept*, since only your
   own files are read on the Mac. Hard rule 5 (everything verifiable on a laptop) is why this is asked. Work starts without the answer.

### Proposed `BEFORE_PILOT.md` entries
- *Before the pilot:* somebody with several accounts can still keep both reading places busy: count readings stopped at a limit per account and refuse for a while (needs a new text), or limit sign-ups.
- *Before the pilot:* read a web page in the worker the same way (T378 covers uploads); run the reading process as a user with no files and no network.

### Owner approval
Needed: yes (`security`). Given on: not yet.

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
