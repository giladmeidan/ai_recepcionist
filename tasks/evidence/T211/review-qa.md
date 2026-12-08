# T211 QA review (one round, commit 7afdbb3)

Checked: every acceptance criterion 1-12 against its test; the unit table of code refusals; the
HTTP tests of the route (roles, failures, two presses, no-call reasons); criterion 9's end-to-end
integration test; the cassette replay; the web component and action tests; the isolation walk and
the CI gate (new files are inside `tests/integration` "rest", `apps/api/tests`, vitest and the
Playwright spec: collected). Ran: `test_preferences.py` whole (13 passed), the two-presses test 3 times (stable).
Mutations run from a scratchpad pytest plugin (no file in the worktree touched):
- `Plan.restricted` made identity (write phase does not drop what was filled meanwhile): the
  two-presses test goes red. Good.
- `_open_fields` returning nothing: two tests go red. Good.
- `_owner_texts` without `business_id = :b`: ALL 13 PASS (finding 1).
- `_open_fields` without `business_id = :b`: ALL 13 PASS (finding 1).

| # | Severity | Where | What is wrong | How to see it fail |
|---|---|---|---|---|
| 1 | major | `tests/integration/test_preferences.py` (no test), `tests/tenant-isolation/test_isolation_matrix.py:983` | No test that one business's suggestion reads only that business's interview and open suggestions. The reads in `onboarding/preferences.py` `_owner_texts` and `_open_fields` carry an explicit `business_id = :b` filter and the session is the user's, so RLS shows every business the user belongs to. A person with two salons would, without the filter, have salon B's interview words sent to the model and into salon A's suggestion and quote, and B's open suggestions would hide A's fields. The isolation walk only has a stranger (404) and "A's session, B's id", never one user with two businesses each holding an interview; `test_without_an_interview...` only fails by luck of earlier tests in the shared database (it passes when run alone). | Drop `and business_id = :b`-style filter in `_owner_texts` (or `_open_fields`) and run `tests/integration/test_preferences.py`: 13 passed (done with `-p` plugin patching `preferences._owner_texts`). Needed: one owner, two salons, B has an interview with a marker, A none: pressing on A answers `no_interview`, and with both interviews the request the fake saw holds only A's words. |
| 2 | minor | `test_preferences.py:298` (failure parametrize) | Criterion 7 names timeout and no key; the table has only overloaded, budget, generic LLMError, invalid JSON. `ProviderTimeout`, the 60 s `asyncio.timeout` wrapper, `RateLimited`, `ModelRefused`, `OutputTruncated`, `SpendLimitReached` and `AuthenticationFailed` (the row-writing "no key" case: 502 `model_unavailable` code, not the 503) and `failure_code`'s order are never exercised. The user effect is one generic message on the screen, so not a major. | Delete the `(ProviderTimeout, ...)` row or the `asyncio.timeout` line in `prepare`: nothing goes red. Add `ProviderTimeout("slow")`, `AuthenticationFailed` and a `failure_code` unit table. |
| 3 | minor | `test_preferences.py:293-322` | "No owner text in logs" is proven only with error objects whose text is `"busy"`, `"over"`, `"odd"`. Changing the warning to log `str(error)` (real SDK errors can echo the request) keeps the test green. | Make the logged `error` field `str(error)`; run: still passes. Give the scripted errors a message holding `SECRET`. |
| 4 | minor | `receptionist-fields.tsx` `Languages` (no behaviour test), criterion 2 | "Another stored language survives a save": only the first render with English on is asserted (`value="he_fr_en"`). Switching English off, then on, with a stored `fr` is never run (components are static-rendered, and the e2e salon has no `fr`), so the save-time list is untested for `["he","fr"]` and `["he","fr","en"]` after toggles. | Change `sent` to drop `others` when English is switched: page test and e2e stay green. Pull `sent` into a pure function and table-test it, or add `fr` to the e2e salon. |
| 5 | minor | `apps/web/src/components/setup-screen.tsx:861` (no test) | The setup PREFERENCES step's new card (in scope) has no test; `setup-screen.test.tsx` is unchanged and the e2e never visits that step. | Remove the link from the `preferences` case: no test fails. |
| 6 | note | `test_preferences_suggest.py` / cassette | By design (builder's FINDING 4) a number the owner pasted in an injection order counts as "known", so only the prompt keeps "050-9999999" out of a greeting. The replay of the real `injected` cassette checks it for one recording only; the eval measures it. Accepted, not a test gap to fix here. Separately, the baseline shows `handoff-the-owner-names` at 1 of 3 (2 dropped): on Haiku the headline story of criterion 4 ("תלונות תעבירו אליי" becomes the handoff text) often falls to the fixed default; for the eval-engineer. | n/a |
| 7 | note | `test_two_presses_at_once...` | Needs both requests to read before either writes to get `["nothing_to_suggest","suggested"]`; the fake model answers instantly and the interleaving is by event-loop timing. Stable in 3 runs here; if CI shows a flake, assert only "exactly one open row, both 200" and accept `all_set` too. | Run it in a loop under load. |

Criteria map (all have a test that would fail except where noted above):
1 page test + e2e screenshots; 2 e2e (save, undo, he first) + page test (fr, see 4); 3 section-pages + sections + e2e;
4 test_preferences (approve `interview`, reject, edit `owner`) + e2e; 5 unit table (field held, covered, en, he+fr,
reply_length, 301 chars, phone, quote not found, defaults); 6 integration + component; 7 integration (see 2, 3) + actions + component focus;
8 integration roles (operator, viewer 403; stranger 404; signed out 401) + isolation walk (see 1) + component read-only + e2e viewer;
9 `test_settings_saved_by_the_owner_reach_the_receptionist_only_at_publish` (old greeting and wishes until publish, new after,
reply-length sentence, reply_language, English off); 10 unit prompt test + planted-import cases; 11 eval set (15 cases, baseline 21/21 safety) + cassettes replayed with no key;
12 strings in both catalogues, focus tests (suggest, approve, reject; save is T102's existing path).

Verdict: changes needed (1 major: no test that a suggestion reads only its own business when the user owns two; 4 minors, 2 notes).
