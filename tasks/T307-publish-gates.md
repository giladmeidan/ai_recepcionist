---
id: T307
title: "פרסום": publish is blocked by four gates (a document, critical facts, an open critical conflict, a handoff with no "when"), shows what changed against the live version in owner words, publishes only the draft the owner saw (`draft_changed`), history and restore; "מוח עסקי" links to it
group: phase-3
track: full
tags: security, ui
depends: Phase 2. Builds beside T301 now; merges after T301 (Q2)
touches:
status: done
lane:
branch: task/T307-publish-gates
pr: 129
done: 2026-12-11
waits:
spend:
---
# T307 — Publish through the gates and roll back

| | |
|---|---|
| Phase | 3 — Receptionist that books, on WhatsApp |
| Track | `full` |
| Tags | `security` `ui` |
| Depends on | Phase 2. Builds beside T301 now; merges after T301 (Q2) |
| Branch | `task/T307-publish-gates` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On a new "פרסום" screen the owner sees each release gate as the server computes it, what changes from the live version and the history with who published; she ticks "קראתי את השינויים ואני מאשר/ת" and publishes exactly what she saw, or restores an earlier version. Serves exit criteria 1 (publish with no developer help) and 7 (publishing versioned, rollback works); product plan 12.4 and 8.3; ADR-025 D6: the critical-facts warning becomes a gate. **No migration.**

### Decisions in this brief (the reviewers hold the build to them)
- **D1 The draft is the compiled Brain named by its content hash, never stored** (ADR-005 note). The publish view returns the hash; publish takes `approved_hash` and compiles again under the publish lock: another hash is 409 `publish_refused` with detail type `draft_changed`, nothing written. Takes in BEFORE_PILOT "Publishing what the owner saw" (publish part only; "Stale saves of the Brain" stays).
- **D2 Gates are an ordered server-side list** in `snapshots/gates.py`: a closed `GateId`, one pure check per gate over inputs read in the service, a result `{id, passed, items}` of codes and ids (never Brain text). The same function feeds the view and the refusal, after the lock. T307's gates: `document` (today's `publish_blockers`: no services, no weekly hours, too long), `critical_facts`, `critical_conflicts`, `handoff`. T303, T306 and T318 each add one member and one check.
- **D3 Where the conflict gate is read:** `snapshots` may import `proposals (read)`, one new file `proposals/reads.py` (open suggestions, moved out of `review.py`, which imports them back; and the conflicting ones: replaces a known value or disagrees with another, T209's cards). A new contract lets `snapshots` reach no other file of `proposals`; `reads.py` imports none of `owner.py`, `review.py`, `brain/writes.py` (the `owner-path` contract follows chains: `receptionist` and later the worker reach `snapshots`). Graph stays acyclic. Overview §3 row and §5(c) change. Rejected: reading it in `onboarding` (publish would live in setup); a gate registry wired in `app.py` (no user yet; T306's and T318's modules sit above `snapshots`, so their briefs decide how their check is passed in).
- **D4 A critical conflict** is a conflicting suggestion about a field a critical requirement reads: `field` checks that field; `weekday_known` that day; `every_service_priced` a price; `has_policy` that topic. `has_service`, `has_employee`, `has_faq` and useful requirements never block. The mapping is exhaustive over the catalog's `Check` (a new check fails a unit test until mapped).
- **D5 `critical_facts`** = coverage's `missing_critical` (missing or waiting) is empty; `critical_by_none` passes, listed apart (Q1). **`handoff`** = the draft's handoff rules have a value. On rebase onto T301 it reads T301's typed handoff rules; what "set" means then follows T301's brief.
- **D6 Rollback is never gated** (the way back from a bad publish) and needs a confirm. **D7** History shows "you" or "another member" (`published_by` = the caller); no names or emails (WS-6).

### In scope
- API (`snapshots` router): `GET .../snapshots/publish` (any member): draft hash, next version, live summary, unchanged, gates, changes from live (null before the first publish), history (`published_by_you`). `POST .../snapshots` body `{approved_hash}` (64 lowercase hex, else 422). `POST .../snapshots/rollback` `{version}` (owner). Owner-only publish and rollback, `not_found` for strangers: as today.
- Changes: `snapshots/changes.py`, pure, over two parsed documents of any schema version: entries keyed by `id`, weekdays by `day`, dated days by `date`, one-row sections field by field; added, removed, changed with before and after.
- Screen `/businesses/<id>/publish` (sidebar "פרסום", last of its group), after the canvas: header; "תנאים לפרסום" with a summary and each gate (עבר / not passed) with its items and a link to fix (setup agent, "מוח עסקי" waiting or conflicts, "הגדרות מזכירה" at the field); "מה משתנה מגרסה N" (סוג, פריט, לפני, אחרי); "היסטוריית גרסאות" (version, live or replaced, date, by, "שחזור" in a `ConfirmDialog`); the publish card (in-flight conversations stay on their version, the checkbox, "פרסום גרסה N", disabled until every gate passes, the box is ticked and something changed). After publishing: a link to "שיחת ניסיון".
- The publish buttons on "מוח עסקי" and in setup's פרסום chapter become links to "פרסום"; the warning box and its code go. Dashboard: the setup card's publish link goes to "פרסום"; it no longer says "ההקמה הושלמה" beside a readiness under 100% (T212 ux minor).
- Every publish caller moves to the hash: `scripts/demo_salon.py` (a refusal names the gates), test helpers. Docs: overview, ADR-005 and ADR-025 dated notes, design README "Publish as built", runbooks `setup-agent.md`, `demo-phase-2.md`.

### Out of scope
- Gates for calendar, simulation and WhatsApp health (T303, T306, T318); the canvas's "חיבורים", "סימולציות חובה", "גרסה קודמת זמינה לשחזור" rows, "חזרה לסימולציה", "שיחת בדיקה קודם" (the playground runs published versions only), "השוואה" between any two versions, the sidebar's version status.
- A stored draft or draft status, names on the history, a gate on rollback, an unpublished-changes banner on "מוח עסקי", stale saves of the Brain.

### Steps (each a commit, `make verify` green; see Q2 for `test_demo_salon`)
1. API: gates, `reads.py`, contracts, changes, the three routes, history; test helpers that complete the critical facts and publish with the hash; every caller moved; `make contracts`.
2. Screen, sidebar, the two links, dashboard; component tests.
3. e2e, docs, demo script; screenshots; the owner looks behind `make start` (sizing rule).
4. Rebase on T301: the handoff gate on its typed rules, its v2 sections in changes with labels, its new publish calls on the helpers.

### Acceptance criteria (U unit · I integration · T isolation · C component · E e2e · V verifier · O owner)
1. Each gate fails and passes on its own: a critical requirement missing or only waiting (`critical_facts`, items name it); one said none passes and is listed apart; a website price that replaces a service's price, two suggestions with different Sunday hours, or a cancellation-policy disagreement block `critical_conflicts`; a conflict about the salon's email or a service description does not; no handoff rules, or handoff rules said none, block `handoff`. (U, I)
2. Publish with every gate passed and the hash from the view creates the next version, moves the pointer and writes `snapshot.published` in one transaction; the same hash again answers `created: false`. (I)
3. Refused, nothing written (no snapshot, pointer or audit row): a hash other than the draft's (an edit after the view: `draft_changed`); any gate failing at publish time, though the view passed (one detail per failed gate, codes only); a malformed or missing hash (422). (I)
4. Roles: admin and viewer read the view (no publish or restore control on screen) and get 403 on publish and rollback; a stranger gets 404 on all three; rollback to another business's or an unknown version is 404; every new route is in the isolation matrix. (I, T, C)
5. Changes: a changed Friday closing time, a new service with its price and duration, a removed FAQ and a changed reply length show as rows with before and after; nothing changed says so and disables publish; the first publish says it is the first version. (U, C, E)
6. History lists versions newest first with live, replaced, date and "you"; restoring v1 from v3 moves the pointer, writes `snapshot.rolled_back`, leaves open conversations on their version and the next publish is v4; the dialog ignores Escape while busy (T216 entry). (I, E)
7. The publish button stays disabled until the box is ticked and every gate passed; each failing gate links to where it is fixed; after publishing the page shows the new live version and a link to "שיחת ניסיון". (C, E)
8. "מוח עסקי", the setup's פרסום chapter and the dashboard link to "פרסום" and publish nothing themselves; the dashboard never says "ההקמה הושלמה" under 100%. (C, E)
9. `make imports` passes with the new contract; a test import of `review.py` or `owner.py` from `snapshots` fails it. (U)
10. `make demo-salon`, `make demo-versions` and `make demo` publish and roll back as before; after `make demo-proposals` a publish is refused and names the conflicts. (I, V)
11. Hebrew RTL and English, 390 and 1280 px, keyboard only; every string from messages; screenshots in `tasks/evidence/T307/`. (V) The owner tries the screen behind `make start`. (O)

### Files likely touched
- API: `apps/api/src/aibos_api/modules/snapshots/{service,router,gates,changes}.py`, `apps/api/src/aibos_api/modules/proposals/{reads,review}.py`, `pyproject.toml` (contracts), `apps/api/tests/{test_publish_gates,test_snapshot_changes,test_snapshot_versions,test_import_boundaries}.py`.
- Tests: `tests/support/publishable.py` (new), `tests/integration/{test_snapshots,test_publish_view,test_brain_routes,test_owner_changes,test_demo_salon,test_receptionist_routes}.py`, `tests/tenant-isolation/test_isolation_matrix.py`, `tests/e2e/{publish.spec.ts,details.spec.ts,setup.spec.ts,suggestions.spec.ts,receptionist-settings.spec.ts,support/chat.ts}`.
- Web: `apps/web/src/app/[locale]/businesses/[id]/publish/page{,.test}.tsx`, `apps/web/src/components/{publish-screen,publish-gates,publish-changes,version-history}.tsx` (new), `publish-form.tsx` (removed), `details-overview.tsx`, `setup-chapter-parts.tsx`, `sidebar-items.tsx`, `app-sidebar.test.tsx`, `business-dashboard.tsx`, `apps/web/src/app/[locale]/businesses/[id]/{page,dashboard.test}.tsx`, `apps/web/src/business/{publish-action,rollback-action}{,.test}.ts`, `apps/web/src/api/{snapshots,brain}.ts`, `apps/web/src/setup/view.ts`, the tests of details, suggestions, setup page and setup screen that render the old form, `apps/web/messages/{he,en}.json`.
- Generated and docs: `packages/api-contracts/*`, `scripts/demo_salon.py`, `docs/architecture/overview.md`, `docs/decisions/ADR-005-*.md`, `ADR-025-*.md`, `docs/design/README.md`, `docs/runbooks/{setup-agent,demo-phase-2}.md`.
- **Shared with T301 at merge:** messages, `packages/api-contracts` (regenerate), the isolation matrix's route rows, publish helpers T301 adds, `overview.md` (other rows). Not touched: `snapshots/{document,compiler,json_schema}.py`, `brain/*`, migrations.

### Tests
- Unit: each gate's check; D4's mapping and its exhaustiveness; changes (keys, first version, unknown section, a v1 document against one with an extra section); hash format.
- Integration: AC 1–4, 6, 10, the lock (a publish waiting on another re-checks gates and hash). Isolation: the three routes. Component: every state of the screen (never published, unchanged, blocked, ready, viewer, refused, changed, unavailable). e2e: the journey (complete, publish v1, change a price, publish v2, restore v1), a blocked gate's link, a stale draft, the busy dialog.

### Review panel
- `reviewer`: always. `security-reviewer`: tagged `security`; publish authorization, the hash binding, a new import edge into `proposals`.
- `qa-reviewer`: tagged `security`; every refusal must have a test that writes nothing. `ux-reviewer`: full track `ui`; a new owner screen in RTL.

### Risks, invariants and what to read first
- Invariants 2, 3 (routes and RLS), 6 (no update path: rollback moves the pointer only), 7, 13 (audit in the same transaction), 14 (strings); the module graph acyclic and `owner-path` unbroken.
- Every test that publishes needs a complete Brain now: use the helper, never a bypass flag in `publish`. The `document` gate wraps `publish_blockers`, which stays in T301's `document.py`.
- Read: product plan 8.3, 12.4; ADR-005, ADR-022 decision 7, ADR-024, ADR-025; overview §3, §5(c), §6; `docs/design/README.md` and `docs/design/screens/Publish.dc.html`; T209's brief (conflict cards); `docs/process/testing.md`.

### Questions for the owner
1. **A critical item you said there is none of** (no phone): does it pass the gate? *Recommended: yes, listed apart as "אמרתם שאין"* (ADR-025 left this to T307). Work proceeds on it.
2. **The demo salon cannot pass:** "תוספות שיער" has no price on purpose (a safety eval case and two cassettes rely on it), so `make demo-salon` is refused once the gate blocks. *Recommended: T301 gives it the price kind "בייעוץ" and moves that case, as it re-records the receptionist's cassettes anyway; T307 merges after T301 (costs no time: T303, T306, T318 follow T301).* Until then `test_demo_salon` is the one expected red on this branch.

### Owner approval
Needed (`security`) · Given on: 2026-12-10, "Yes, approve both": the brief as written, Q1 and Q2 on their recommendations (T307 merges after T301).

---

## Build log — written by `builder`

Steps 1-3 built; step 4 (T301 merged in) is not mine. Commits: `a6bc1705` API gates/hash/changes/restore, `5ee5f565` screen, `93b1af4e` e2e + screenshots, then the docs commit.
- **Built:** gates (`document`, `critical_facts`, `critical_conflicts`, `handoff`) after the lock; publish takes `approved_hash` (409 `publish_refused`, `draft_changed`; a failing gate: one detail per gate, `loc=[gate, *items]`); changes view; history with "you / another member"; ungated restore; screen "פרסום" with gates, changes, history, restore dialog; links from "מוח עסקי", setup, dashboard. No migration.
- **Decisions:** `critical_facts` excludes `handoff_rules` (the `handoff` gate owns it, a none does not satisfy it); `GateResult.apart` lists the nones; a raw field or section code with no label shows as the code; `publish-panel.tsx` added (client; the checkbox is tied to hash AND live version, and any answer empties it); `publishWarning` removed; dashboard says "ההקמה הושלמה" only at 100% (new `percent` prop); `call.ts` refused results carry `details`; `publish-gates.tsx` is `"use client"` (the kit's `useCatalog`; only e2e caught it).
- **Deviations:** table wrappers got `relative` (a sideways scroll at 390 px came from the wide table); `receptionist-settings.spec` deletes the preferences row after `publishSalon` (the gates now need handoff rules, the spec's premise is an empty profile); `suggestions.spec` uses two services that disagree on the description only (a price disagreement now blocks, which `publish.spec` shows).
- **Hebrew drafted (owner reviews):** תנאים לפרסום; מה משתנה מגרסה N; מה יפורסם; היסטוריית גרסאות; שחזור; לשחזר את גרסה N?; לא עכשיו; חיה / לא חיה; אתם / חבר צוות אחר; קראתי את השינויים ואני מאשר/ת שהמזכירה תענה לפיהם (and the first-version "הטיוטה"); פרסום גרסה N; אמרתם שאין:; שיחת ניסיון; המוח העסקי מלא ב-N%; נוסף / שונה / הוסר; the four gate titles (המסמך שהמזכירה תענה ממנו תקין, כל העובדות הקריטיות מולאו, אין סתירה בעובדה קריטית, כללי ההעברה לאדם מוגדרים) and their hints and links (לשירותים, לשעות הפעילות, למוח עסקי, להשלמה עם סוכן ההקמה, להגדרות מזכירה); the refusals (הטיוטה השתנתה ...). Keys: `Publish.*`, `Sidebar.publish`, `Dashboard.links.*`, `Dashboard.brainPercent`.
- **Docs:** design README "Publish as built", overview 5(c), runbooks setup-agent and demo-phase-2, dated notes in ADR-005 and ADR-025. Screenshots: `tasks/evidence/T307/` (he 390 and 1280, en 1280, a failing gate, the changes at both widths, the restore dialog).
- **Commands:** `make lint`, `make typecheck`, `make imports` (22 kept), `make contracts` + `contract-check` (in sync): ok. `make test`: 2841 passed, 1 skipped; web 4112 passed. `make e2e`: 69 passed, 2 failed (below). `make integration`: 51 failed, 2179 passed: 22 in `test_demo_salon`, 22 in `test_evals` (its salon copy uses the demo script: "release gates are not passed: critical_facts (services.prices)"; the brief named only `test_demo_salon`), 7 in `test_worker_process` (signal tests, load: 44 passed alone). `make tenant-isolation`: 1028 passed, 7 failed: the shared DB already has T301's migrations 20261210160000/1 that this branch lacks (schema self-check [real], hours-entry 404 rows). `make demo-salon` refuses as in Q2.
- **Open (closed in Step 4):** `test_demo_salon` red until T301 prices "תוספות שיער" (Q2). At the T301 merge (`git merge origin/main`, never rebase): typed handoff rules change `HANDOFF_REQUIREMENT`, the `complete_critical_facts` helper SQL, `fill`, and `tests/e2e/support/publish.ts`; regenerate `packages/api-contracts` and merge the messages files by hand. e2e `websites` fails ("שתי הצעות חדשות", 16 shown) and `documents` failed once (passed alone): a long-running worker of the main checkout (`python -m aibos_workers`, since 17:01) shares the stack; my diff touches neither (no change under workers, sources, proposals reads). Not proven on main: re-run both when that worker is stopped.
- **Fix pass** (review of 000fd957), commits `808f59e7` web + changes.py, `c9969f0d` API + tests, the e2e/screenshot commit after: R1 `808f59e7` (key fields dropped from added/removed rows, a list of objects is one keyed row per element `handoff_rules[complaint].action`, values worded: topic, category, languages, dates, actions; unit test + component test that no raw code reaches the table); U1 `808f59e7` (stacked cards below `sm`, table from `sm`); U2 `808f59e7` (test chat only when live, `tryFirst` removed, the playground's empty state links to "פרסום": draft Hebrew "לדף הפרסום"); U3, U4 (`ScrollBox` extracted from `FactsTable`), U5 (sr-only "אין ערך", `aria-describedby`, muted), U6 (first 8, "ועוד N פרטים"), R7 (link to "למוח עסקי"), dialog focus on "לא עכשיו" (`ConfirmDialog focusCancel`, a kit prop) all `808f59e7`; S1 `c9969f0d` (`published_by` replaced by `published_by_you` in every response; contracts regenerated); S2, R3, R4/Q3 (a lock-held publish and a suggestion arriving), R5 (`_keep`), R6 (BEFORE_PILOT entry removed), Q4, Q5 `c9969f0d`; e2e: new assertions for cards, dialog focus, no test chat before a publish. Not done: R2/Q2 (step 4), U7 and S3-S5 (notes). New Hebrew drafts: `Publish.changes.noValue` (אין ערך), `.keys.*` and `.values.hand_off/take_message` (the wording of T301's rule screen, to be deduplicated at step 4), `.fields.action` (פעולה), `Publish.gates.more`, `Publish.gates.document.toDetails`, `Publish.history.byLabel`, `Playground.neverPublishedLink`. Results: lint, typecheck, imports, contract-check ok; `make test` 2843 passed (web 4124); integration files touched 72 passed; `make e2e -g publish` 7 passed.
- **Step 4** (T301 merged in, `git merge origin/main`, never rebased; merge commit `ea5c7bdd`). Conflicts: submit-button (both props kept), the two test files (imports), `openapi.json` (took main's, `make contracts`). Messages merged cleanly. Findings -> commits:
  - Handoff gate on T301's typed rules -> `13b38d4f`, `5c04c1af`. **Decision:** passes when handing over is ON and there is a "when": a typed rule that hands over OR the owner's words (T211 "more cases"); T301's defaults (person asked for, complaint) hand over, so an untouched business passes (the document is the same as saving the defaults, Q4); items `handoff_off`, `no_handoff_rule` (worded in `Publish.gates.handoff.items.*`, links `#receptionist-permissions` / `#receptionist-rules`). Mirrors T301's `handoffSet` (typed or words). Why the words stay: the e2e `publishBookingSalon` saves `handoff_rules: []`, and the prompt says "no typed rules: hand over where the owner's wishes say". So `complete_critical_facts` (SQL, e2e) keeps writing the words, as a second "when"; `critical_facts` still leaves `preferences.handoff_rules` out. The catalog requirement stays critical for readiness (T301's, not touched).
  - Changes view of the v2 `configuration` section -> `13b38d4f`: worded with T301's `Receptionist.configuration.*` (section, switch labels, On/Off, "Always on", rule case and action, as usual/message only) and `Receptionist.handoff.label` for the free text; `Publish.changes.keys`, `.values.hand_off/take_message`, `.fields.action` and `.fields.handoff_rules` removed (deduped). First publish after a v1 live lists the whole configuration as added (truthful, 7 rows).
  - R2/Q2 (AC10) -> `5c04c1af`: in `test_make_demo_proposals_adds_suggestions...` after `demo-proposals`, `publish_brain`, `seed_salon` (demo-salon) and `run_versions` are refused naming `critical_conflicts (services.prices)`, nothing written, live and open suggestions untouched. A publish with no change is refused too (gates run before the "unchanged" answer). `test_versions_keeps_a_kind...` lost its "no price kind" case (not publishable any more).
  - `test_demo_salon` is green (37 passed). "בייעוץ" is a price: `every_service_priced` reads `price_kind` (on_consultation counts, no amount needed), unit test added; the verifier's warning came from his old local demo salon, made before T301 priced it. No bug.
  - T301's publish calls: its tests use `publish_draft` (`test_snapshots`), scripts/demo_salon.py already used the view's hash; `test_brain_routes` empty-Brain gates now `{document, critical_facts}`; isolation matrix `seed_salon` reads one hours row (`limit 1`) -> last commit.
  - Docs: design README, ADR-025 note, runbooks `demo-phase-2`, `review-suggestions`. New Hebrew drafts (owner reviews): `Publish.gates.handoff.hint` (המזכירה לא תוכל להעביר שיחה לאדם:), `.items.handoff_off` (ההעברה של שיחה לאדם כבויה.), `.items.no_handoff_rule` (לא נקבע מתי להעביר שיחה לאדם: אין כלל שמעביר, וגם אין מקרים במילים שלכם.).
  - Results: `make lint`, `typecheck`, `imports` (22 kept), `contract-check`: ok. `make test`: 3028 passed, 1 skipped; web 4160. `make tenant-isolation`: 1127 passed (a first run: 4 failed, the hours-entry cases, fixed in the last commit). `make integration` (whole): 2391 passed, 5 skipped (the earlier red `test_demo_salon`, `test_evals`, `test_worker_process` are green). `make e2e -g 'publish|playground|receptionist'`: 21 passed; `setup.spec` + `details.spec`: 3 passed. e2e `websites`/`documents` not re-run (not in this subset).

- **Verifier fixes** (the verification of `2e4fe104`):
  - F1 raw codes in the changes table -> `fdb28d39`, `aa5166c1`. Cause: the coded-value check looked at the last path part (`kind`), not the catalogue name (`price_kind`), and the unit test used a field name the API never sends. Now `price.kind` is worded with the existing `Publish.changes.values` (the same words as the Brain's services form), the currency `ILS` is the shekel sign (new key `values.ILS`, "₪" in both languages). **Decision:** a `source` is provenance (who stands behind a fact), not something the owner changed: `changes.py` never makes a row of it (an edit of a website fact that also changes its source shows only the fact); a source alone is no change. Unit test in `test_snapshot_changes.py`. The page test now walks every enum of `packages/domain-schemas/snapshot-v2.schema.json` and fails for an enum that has no place in its map, and for any code that reaches the table.
  - F2 `make demo-salon` refused on a salon made before T301 -> `f3b2b16f`, `28657629` (a type narrowing). `add_missing` now also fills a field with no value (null) of a service the file names, from the file (`completed_service`); a value that exists, an owner's edit, is never touched; a result that would not validate is skipped. Local-only check unchanged. Integration test `test_a_salon_made_before_a_field_was_in_the_file_is_brought_up_to_it` (old salon without the price kind: refused, then `seed_salon` fills it and publishes, the owner's edit on another service is equal, a second run writes nothing).
  - Results: `make lint`, `typecheck`, `imports` (22 kept), `contract-check` ok. `make test`: 3029 passed, 1 skipped; web 4162. `pytest tests/integration/test_demo_salon.py test_publish_view.py`: 55 passed. `make e2e -g publish`: 7 passed. Screenshots retaken (own API 8310 and web 3310, stopped after): `tasks/evidence/T307/verify-changes-he-1280.png`, `-he-390.png`, `-en-1280.png`. Not run: `make tenant-isolation` (no route or policy changed).

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

### Code — `reviewer` (commit 000fd957)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| R1 | major | `snapshots/changes.py:65-71`, `publish-changes.tsx:21-41` | Changes table shows raw codes (`topic: parking`, English field names) and Python reprs of lists of objects (T301's `handoff_rules`) | fixed in 808f59e7 |
| R2 | major | `test_demo_salon.py` | AC10 (demo-proposals then publish is refused naming the conflicts) untested and unverified | fixed in 88f380fd (step 4, after the T301 merge ea5c7bdd) |
| R3 | minor | `test_publish_view.py:382-444` | AC6: no test that open conversations keep their version after restore | fixed in c9969f0d |
| R4 | minor | `test_snapshots.py:926-969` | A waiting publish re-checking gates (not only the hash) untested | fixed in c9969f0d |
| R5 | minor | `service.py:418-441` | `_history` repeats `pick_versions` | fixed in c9969f0d |
| R6 | minor | `BEFORE_PILOT.md:144-147` | "Publishing what the owner saw" entry still listed though T307 takes it in | fixed in c9969f0d |
| R7 | minor | `publish-gates.tsx:56-64` | `document_too_large` has no link to where it is fixed | fixed in 808f59e7 |

Verdict: changes needed.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| S1 | minor | `snapshots/service.py:90-99` | Publish/rollback/live responses carry `published_by` (another member's user id) | fixed in c9969f0d |
| S2 | minor | `test_publish_view.py:264-278` | Role test omits `operator` | fixed in c9969f0d |

Notes, no action: gate inputs read across several statements (S3); RLS on snapshots is membership-only, Data API off (S4, pre-existing); the tick is UI-only, the server binds `approved_hash` (S5). Verdict: ready.

### Tests — `qa-reviewer`

Q1 = R3, Q2 = R2, Q3 = R4 (minors). Q4 minor: no test that resolving a conflict unblocks publish (fixed in c9969f0d). Q5 minor: rollback version upper bound, 63/65-char hash, role check before hash (`NOT_THE_DRAFT` as admin gives 403), `history_truncated` true (fixed in c9969f0d). Verdict: ready.

### Screens — `ux-reviewer` (screenshots and code; not run live)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| U1 | major | `publish-changes.tsx:82`, `version-history.tsx:91` | At 390 px before/after and restore are off-screen; stacked cards below `sm` | fixed in 808f59e7 |
| U2 | major | `publish-panel.tsx:139-146`, `playground-never-published.tsx` | "שיחת ניסיון" before a first publish loops publish → playground → Brain → publish; tooltip promises a draft test | fixed in 808f59e7 |
| U3 | minor | `publish-panel.tsx:121-125` | Approval checkbox centred (`justify-start`) | fixed in 808f59e7 |
| U4 | minor | same two tables | Scroll regions not keyboard/SR friendly; reuse the `FactsTable` wrapper | fixed in 808f59e7 |
| U5 | minor | `publish-changes.tsx:46`, `publish-panel.tsx:132` | "—" announces nothing; disabled reason not tied by `aria-describedby`, error colour | fixed in 808f59e7 |
| U6 | minor | `publish-gates.tsx:20` | 16-item missing-facts list; first 6-8 and "ועוד N" | fixed in 808f59e7 |
| U7 | minor | dashboard, setup ready chapter | "ready to publish" wording while gates may block | owner wording |

Notes for the owner's wording: `ownerOnly` plural, "אמרתם שאין:" inside a passed gate, English "by them", prices without currency, restore dialog focus (fixed in 808f59e7). Verdict: changes needed.

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

Verifier run on `2e4fe104` (the T301 merge in), 2026-12-11. API on 8310, web on 3310 (the worktree, `APP_ENV=local CALENDAR_DEMO=1`, `API_BASE_URL` to 8310), shared local stack, the demo account. No model calls. Screenshots: `tasks/evidence/T307/verify-*.png` (six). Two states of the owner's local demo salon changed, see Findings.

**Result, 11 criteria: met 7 (AC1, 2, 3, 6, 7, 8, 9); met with a defect 2 (AC5, AC11: raw codes in the changes table, F1); partly met 2 (AC4: roles and stranger not seen live; AC10: `make demo-salon` refused on the old local salon, F2). Suites and CI green; one e2e (`documents`) red here, not in T307's diff.**

AC1 gates (met)
- `critical_facts`: the demo salon (made before T301) had "תוספות שיער" with no price kind. `GET .../snapshots/publish` -> `gate critical_facts FAILED ['services.prices']`; screen shows "לא עבר", item "מחירי הטיפולים", links "להשלמה עם סוכן ההקמה" / "למוח עסקי" (href of "למוח עסקי" `/details`). A never-published business (TT219) -> `document FAILED ['no_services','no_weekly_hours']`, `critical_facts FAILED [hours.sunday ... policies.payment_methods]`.
- `critical_conflicts`: a script suggestion `טיפול הזנה לשיער` price 190 vs 170 -> `gate critical_conflicts FAILED ['services.prices']`, screen link "לבדיקת ההצעות" (`verify-gate-conflicts-he-1280.png`). A suggestion changing the description of "עיצוב גבות" -> all four gates `passed`. Keeping the current value on the card in "מוח עסקי" -> `critical_conflicts passed` again.
- `handoff`: "הגדרות מזכירה", handing over off, Save -> `gate handoff FAILED ['handoff_off']`, link `...receptionist#receptionist-permissions` (`verify-gate-handoff-he-1280.png`); on again -> passed, and the draft hash returns to the earlier value `30a2f884...`.
- Not run live: the "none" case listed apart, `no_handoff_rule`, the two other conflict kinds (Sunday hours, cancellation policy). `pytest apps/api/tests/test_publish_gates.py` 12 passed; `tests/integration/test_publish_view.py` 17 passed.

AC2 publish and replay (met)
- UI: ticked the box, "פרסום גרסה 24" -> page shows "גרסה 24 חיה", "גרסה 24 פורסמה. מעכשיו המזכירה עונה לפיה.", link "שיחת ניסיון".
- `snapshots` v24 `created_at 05:15:40.434427`; audit `snapshot.published {"version": 24, "previous_version": 23}` with the identical `created_at` (one transaction). Same hash again: `POST .../snapshots` -> `{"snapshot":{"version":24,...},"created":false}` HTTP 200; snapshot count stays 24.

AC3 refusals write nothing (met)
- Failing gate, current hash: `409 publish_refused`, `details [{"loc":["critical_facts","services.prices"],"type":"critical_facts"}]` (also `critical_conflicts`, `handoff/handoff_off`: codes only, no Brain text). Wrong hash: `409 ... "type":"draft_changed"`. `{"approved_hash":"XYZ"}` -> 422 `string_pattern_mismatch`; `{}` -> 422 `missing`. After each: `select count(*) from snapshots` = 23, `snapshot.published` audit = 23 (unchanged).
- UI draft_changed: tab 1 on the publish page with the box ticked, tab 2 changed a price (80 -> 85) and saved, tab 1 "פרסום גרסה 24" -> red text "הטיוטה השתנתה מאז שהוצגה. עברו על השינויים שוב ואשרו.", box emptied, button disabled, changes table now lists the 85 row (`verify-draft-changed-he-1280.png`). Count still 23.

AC4 roles (partly unverified)
- Not verified live: admin/viewer on screen and 403s, a stranger's 404. Creating test accounts and memberships was denied by the permission system, so I did not. Proof taken from tests: `make tenant-isolation` 1127 passed (matrix rows for all three routes: `grep -n "snapshots" tests/tenant-isolation/test_isolation_matrix.py`), `test_publish_view.py` 17 passed (roles incl. operator).
- Live, as owner: rollback of version 9999 -> 404 `not_found`; rollback `{"version":1}` on another business that has no v1 -> 404; rollback `{"version":0}` -> 422; unknown business -> 404; no token -> 401.

AC5 changes (met on the rows; defect in how values read, F1)
- Friday closing `13:00 -> 14:00` (row "שעות פעילות · יום שישי / סגירה"), a new service with price and duration (rows שם, סוג מחיר, מחיר 95.00, מטבע, משך (דקות) 45), a removed FAQ (rows שאלה/תשובה, "הוסר"), reply length `קצר -> מפורט`, T301 rows "מה המזכירה רשאית לעשות / להציע שירות נוסף כבוי -> פעיל" and "להעביר שיחה לאדם פעיל -> כבוי". `verify-changes-he-1280.png`, `-390.png`, `-en-1280.png`.
- Nothing changed: after publishing v24 -> "אין שינויים מגרסה 24. אין מה לפרסם.", publish button disabled. First version: TT219 -> "זו הגרסה הראשונה, אז אין למה להשוות. המזכירה תענה לפי כל מה שבטיוטה."
- F1: the rows are not all in owner words (see Findings).

AC6 history and restore (met)
- Newest first, live badge, "אתם", date; after restore v24 shows "לא חיה" above live v23. Restore dialog "לשחזר את גרסה 23?" with "מה שבטיוטה לא נמחק"; focus opens on "לא עכשיו"; Escape closes it (idle); keyboard only: Enter opens, shift+Tab to "שחזור גרסה 23", Enter confirms.
- `snapshot.rolled_back {"to_version": 23, "from_version": 24}`; `GET .../snapshots/live` -> `version 23`; no new snapshot row (24); page "הטיוטה תהיה גרסה 25". Not run live: v1 from v3 with open conversations, Escape while busy (an in-flight restore is too short to hit); covered by `test_publish_view.py` and e2e `publish`.

AC7 button states and links (met)
- Disabled with an `aria-describedby` reason while a gate fails ("אי אפשר לפרסם עד שכל התנאים עוברים"), while unchanged, and while the box is empty; enabled only with the box ticked, all gates passed and a change. Links seen: handoff -> `/receptionist#receptionist-permissions` (href read), conflicts -> `/details` (href read), critical facts -> "להשלמה עם סוכן ההקמה" and "למוח עסקי" (`/details`), document -> "לשירותים", "לשעות הפעילות" (labels seen on TT219, hrefs not read). After publishing: the new live version and "שיחת ניסיון".

AC8 links (met)
- "מוח עסקי" header button "לפרסום" -> `/publish`; no publish control on that page; the publish buttons are gone. Setup chapter and dashboard: covered by e2e `setup` ("setup in English ... and the publish gates" passed) and `details`; the dashboard percent text was not walked live.

AC9 import contract (met, by test)
- `make imports` -> `snapshots reaches proposals only through reads.py KEPT`, `Contracts: 22 kept, 0 broken.`; `pytest apps/api/tests/test_import_boundaries.py -k snapshots` 9 passed, including the cases "snapshots imports proposals.review" and "snapshots imports proposals.owner" that must break.

AC10 demo scripts (partly met, F2)
- `make demo-salon` on the existing local salon (pre-T301 data) -> `The salon cannot be published; these release gates are not passed: critical_facts (services.prices)`, exit 2. It names the gate, but a repeatable command that cannot repair stale local data is a surprise for the owner (F2). `make demo-proposals` -> "Added 0 suggestions ... Already in the Brain, skipped: 14" (the owner accepted them earlier), so the "refused after demo-proposals" path was shown with my own conflicting suggestions instead (AC1/AC3). `demo-versions` and `demo` not run (they publish through the same refused path); the integration run covers them (CI `integration-rest` green).

AC11 Hebrew, English, widths, keyboard (met with F1, F3, F4)
- Hebrew 1280 and 390 (`document.documentElement.scrollWidth` = 390 at 390, no sideways scroll; cards stacked), English 1280 (`dir=ltr`, all strings English), dialog and publish by keyboard. Screens: blocked, ready, ticked, refused, published, restored, never published, empty changes. Empty and error states: never published (TT219) and the refused publish seen; "unavailable" (API down) not walked.
- The owner's try (O) is not part of this run.

Suites and CI
- `make lint`, `make typecheck`, `make imports`, `make contract-check`: exit 0. `make test`: `3028 passed, 1 skipped`; web `4160 passed`. `make tenant-isolation`: `1127 passed in 536.39s`.
- `make e2e E2E_ARGS="-g 'publish|playground|receptionist|websites|documents'"`: 23 passed, 1 failed, 1 did not run. Passed: `publish` x2, `playground` x5, `receptionist-settings` x10, `websites` x2, details, setup, suggestions. Failed: `documents.spec.ts:101` ("refused.txt" row stays "ממתין לקריאה", expected failed; 60 s timeout), again on a run of `-g documents` alone (1 failed, 1 did not run, 1.2 min). The main checkout's `python -m aibos_workers` (pid 85657) was running throughout and shares the database; the diff has no file under `apps/workers`, `modules/sources`, `websites` or `documents` (`git diff --name-only origin/main...HEAD | grep -E "workers|sources|websites|documents"` empty). Not proven on main because I may not stop that worker; `websites` passed this time.
- `gh pr checks 129` (head `2e4fe104`): checks, integration-rest, integration-timeouts, integration-worker, isolation-e2e, verify, GitGuardian all pass. `isolation-e2e` includes `documents` and passed, which supports an environment cause.

Two things the brief did not list
- Turned handing over off and saved, then back on: the first click on "שמירה" after a toggle twice did nothing (no request; "יש שינויים שלא נשמרו" stayed), the next click saved. Possibly my click on the sticky bar; not reproduced under test. T301's screen, not T307. Reload showed the saved state correctly.
- Published with a stale tab open (draft_changed) and restored while the draft held unpublished edits: the draft was kept, next version 25. Both behaved.

Findings
- F1 (minor, owner words): the changes table shows raw codes: price kind `fixed`, `on_consultation`; currency `ILS`; and a field labelled `source` with values `website`, `owner`, `interview` (appears on every changed entry or the preferences, i.e. provenance noise the owner never asked for). Visible in `verify-changes-he-1280.png`, `-390.png`, `-en-1280.png`. The review's R1 fix covered topics, categories, languages and handoff words, not these. Prices have no currency sign (known U-note). The brief asked for no raw codes in owner words: not met for these.
- F2 (minor): the demo salon in the shared database predates T301's price kind, so `make demo-salon` is refused (see AC10). Fixed here by setting "תוספות שיער" to "אחרי ייעוץ" in the app; the script's `add_missing` never updates an existing service.
- F3 (cosmetic): in a blocked gate the "document" items render in a smaller type than the critical-facts list (390 px).
- F4 (note): an empty Brain passes the `handoff` gate (T301 defaults hand over), as decided at step 4.
- State I left in the local demo salon (not the owner's data in any file): live is v23 (rolled back from v24), draft has my test edits (a service "טיפול בדיקה של הבודק", the FAQ "האם יש חניה?" removed, Friday closes 14:00, men's haircut 85, reply length detailed, "offer another service" on, the price kind set, an open description suggestion for "עיצוב גבות"). The `demo-versions` flow will publish them if run.

Definition of done (from `docs/process/definition_of_done.md`, lines that apply)
- Every acceptance criterion met, seen working: NOT MET as written (AC4 roles not seen live, AC5/AC11 raw codes, AC10 demo-salon refused on the stale local salon).
- CI green on the latest push: met (`gh pr checks 129`, head `2e4fe104`: all pass).
- New behaviour has tests: met (new test files run: 115 + 17 passed; `make test` 3028; isolation 1127).
- Review ran, no open blocker or major: not mine to tick; the Review table shows all fixed.
- No secrets or real data: met (local test values only; the throwaway auth accounts I tried to create were refused and none exist).
- Docs updated: not checked beyond the files the build log lists.
- `security`: authorization tested for the wrong user and wrong business: met by the isolation matrix and `test_publish_view.py`; not walked live (AC4).
- `ui`: Hebrew RTL and English, 390 and 1280, keyboard: met; screenshots in `tasks/evidence/T307/`; empty, loading, error states: empty and error seen, "loading" and "API unavailable" not walked; no hard-coded strings: the raw values in F1 come from data, not from the messages files; `make e2e` passes: not met locally for `documents` (above), CI `isolation-e2e` passes.

---

## Outcome — written by the orchestrator

- Pull request: #129, merged 2026-12-11 on green `verify`, after T301 (merged in at ea5c7bdd, never rebased).
- Works: "פרסום" blocks a publish while the Brain lacks a document, critical facts, has an open critical conflict, or hands over to a person with no "when" (T301's typed rules or the owner's words); shows what changed against the live version in owner words; publishes only the draft the owner saw (`approved_hash`, 409 `draft_changed`); history newest first and restore. `make demo-salon` fills empty fields of the demo's own services.
- Evidence: CI green; verifier 7 of 11 met, 2 met with F1 (fixed in fdb28d39, screenshots retaken), AC4 live roles only by tenant-isolation (1127 passed) and route tests, AC10 shown with own suggestions; e2e `documents` failed locally beside the main checkout's worker, green in CI.
- Added to `BEFORE_PILOT.md`: comparing any two versions, names on the history, the draft status in the sidebar, an unpublished-changes banner on "מוח עסקי" (one entry); T307's own "Publishing what the owner saw" removed.
- Docs, rules or skills changed because of what we learned: ADR-025 note, design README, runbooks. Lesson: a task that waits for another's typed data merges `main` in at the end as a planned step; it worked, with four conflicts.
