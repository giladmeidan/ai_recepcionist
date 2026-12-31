---
id: T228
title: "הגדרות המזכירה" is the screen's name in the sidebar, links and page title; a signed-in owner on `/` lands on the businesses list (full track: the redirect reads the session)
group: upgrades
track: full
tags: ui, security
depends:
touches: `apps/web`, `tests`
status: verifying
lane: T228 thread
branch: task/T228-sidebar-settings-name
pr: 214
done:
waits: built now, merged after #211 and #213 (owner, 2026-12-31, T228-1)
spend:
---
# T228: one name for the settings screen, and `/` takes a signed-in owner to their businesses

## Brief — written by `planner`

### Goal
The settings screen is called "הגדרות המזכירה" in the sidebar, in every link and in the browser tab, as in its own heading. A signed-in
owner who opens `/` or `/en` lands on "העסקים שלי" instead of the welcome page. A convenience the owner asked for (`tasks/DECIDED.md`,
2026-12-11; T228-1, 2026-12-31); no phase exit criterion depends on it.

### In scope
- **A. The name.** The six strings in `apps/web/messages/he.json` (lines about 240, 521, 593, 1287, 1745, 1923) take the ה: "הגדרות המזכירה",
  "להגדרות המזכירה", "בהגדרות המזכירה: ״{describe}״", "הגדרות המזכירה – AI Business OS". Line 1746 (the h1) and `en.json` are already right.
  Code comments and living docs that quote the old name follow (Files).
- **B. The redirect.** `/` and `/en` check the session on the server: signed in is a redirect to `/businesses` in the same language; not signed
  in (no cookie, broken, expired, refused) is the welcome page as today; a session that cannot be checked (Auth down) is also the welcome page.
- **This reverses a recorded choice, on purpose.** T075 D3 / T073 Q7 kept `/` and `/en` prerendered so that no session is read there, and
  `tests/e2e/urls.spec.ts` (lines 73-101) pins it. They are now rendered per request. No ADR records the old choice, so none needs a note.
  `HeaderFrame` and `AuthFrame` still read no cookie; only the reason in their comments changes.

### Out of scope
- Sign-in, sign-up, sign-out, permissions, the API, the database, the proxy's behaviour. `/sign-in` keeps showing its form to a signed-in person.
- Account entries on the welcome page or the 404; opening the one business directly; any look or text of the welcome page.
- The T212 entry of `BEFORE_PILOT.md` ("next task that touches הגדרות מזכירה"): it is about screens this task only renames. It stays there.
- The old name in frozen records: `tasks/`, `docs/design/screens/`, the finished plans (`docs/plan/phase-2-plan.md`, `phase-3-plan.md`,
  `setup-ux-plan.md`). Also `docs/product/product_plan.md` (a change there needs its own yes), `HANDOFF.md` (the coordinator's) and `packages/eval-datasets/*.yaml`: the baselines hash those files whole.

### Steps
1. The redirect with its tests, and the comments and README lines that say the home page is static. Checks green.
2. The name: `he.json`, code comments, the docs that no open pull request touches. Checks green; open the pull request.
3. **Last, only after #211 and #213 are merged and `main` is brought in:** the old name in `docs/design/README.md`,
   `docs/runbooks/setup-agent.md`, `docs/runbooks/book-in-playground.md`. Do not touch these three before. Grep again: both pull requests may bring
   new uses of the old name (#211 adds some in its docs).

### Acceptance criteria
1. `grep -rn "הגדרות מזכירה" apps docs --include=*.json --include=*.ts --include=*.tsx --include=*.md` finds only the three finished plans,
   `docs/design/screens/canvas.json`, `docs/product/product_plan.md`, and `apps/web/src/messages.test.ts`, which forbids it.
2. In Hebrew the sidebar item, the tab title and the h1 of `/businesses/<id>/receptionist` say the same name; the links from "פרסום" and the setup say
   it too. English is unchanged.
3. Signed in, `GET /` is a 307 to `/businesses` and `GET /en` a 307 to `/en/businesses`, with `maxRedirects: 0`: not a 200 that redirects later.
4. Signed out, `/` and `/en` answer 200 with the welcome page (heading, "sign in", "sign up"), `cache-control` has `no-store`, no `x-nextjs-prerender`.
5. A garbage session cookie, and an expired session whose refresh token Auth refuses, each end at the welcome page: 200 at the first answer.
6. Auth down: when the session cannot be checked, `/` and `/en` answer 200 with the welcome page, no error page, and wait no longer than the existing deadline.
7. No loop for a session the web accepts and the API refuses: `/` goes to `/businesses`, that goes to `/sign-in?next=%2Fbusinesses`, and `/sign-in` answers 200
   with its form even with a session cookie the web accepts.
8. After sign-out, `/` in the same browser shows the welcome page.
9. `proxy.ts` differs from `main` in comments at most; nothing changed under `supabase/`, `apps/api/`, `.github/`, `scripts/`, `docs/process/`.

### Files likely touched
- `apps/web/src/app/[locale]/(shell)/layout.tsx` and a new `layout.test.tsx` beside it; `apps/web/messages/he.json`.
- `tests/e2e/urls.spec.ts`, `tests/e2e/statuses.spec.ts`.
- "The home page is static", to correct: comments in `apps/web/src/components/{header-frame,auth-frame,locale-switch}.tsx` and
  `apps/web/src/account-entries.test.ts`; `apps/web/README.md` lines 367, 382, 639. `header-frame.tsx` also says a signed-in person on `/` sees no entries: now only a 404.
- Old name in comments: `apps/web/src/components/{publish-changes,publish-gates,receptionist-settings}.tsx`, `app-sidebar.test.tsx`, `tests/e2e/receptionist-settings.spec.ts`.
- Old name in docs: `docs/plan/mvp_dev_plan.md`, `docs/architecture/modular-business-os.md`, `docs/runbooks/demo-phase-{2,3}.md`; step 3's three.
  `demo-phase-3.md` step 1 opens `/` to sign up: add "sign out first if you are signed in".

### Tests
- **Web unit** (`(shell)/layout.test.tsx`, he and en; the mocks of `businesses/(list)/page.test.tsx` are the model): a session redirects to the right language's list; null
  renders the page in its frame; `AuthUnavailableError` renders the page; any other error is thrown on, not swallowed; an unknown locale is a 404 with no session check.
- **Browser, `urls.spec.ts`:** the two "is a prerendered page" tests become AC 4. The `/sign-in` test after them existed to prove those could fail; fold it in.
- **Browser, `statuses.spec.ts`:** one signed-up owner: AC 3, the `/sign-in` part of AC 7, then AC 5 and AC 8. Make the bad cookies from the real one (`support/api.ts` shows its
  format; keep its name and chunks), so the test fails if the name is wrong. Never print a cookie value.
- `(list)/page.test.tsx` already pins "API refuses, go to sign-in" (the rest of AC 7); keep it. AC 6 in the browser is the verifier's: the web app with `SUPABASE_URL` on a closed port and an expired cookie.
- **Run on this cloud machine:** `pnpm --dir apps/web test`, `make typecheck`, lint of the changed files, and `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off urls.spec.ts statuses.spec.ts
  receptionist-settings.spec.ts'`. No other whole stage; CI is the gate.

### Review panel
- `reviewer`: always. `security-reviewer`: tagged `security`, a public page now reads the session (caching, fail-open only to a public page).
- `qa-reviewer`: tagged `security`; a pinned test is replaced, so its replacement must be able to fail. `ux-reviewer`: full track and `ui`; the Hebrew name on each screen, he and en.

### Risks, invariants and what to read first
- **Where the check sits.** `(shell)/loading.tsx` starts the response before the page runs, so a redirect thrown in `page.tsx` arrives after a 200. In the layout it is a real 307:
  `businesses/(list)/layout.tsx` does this. `currentSession()` (`auth/session.ts`) is the verified check that returns null; `requireUser` would send visitors to sign-in. Rejected: the
  proxy, whose written rule is that it never redirects on the session's account; and the unverified cookie.
- **The catch.** Only `AuthUnavailableError` means "show the welcome page". Next's redirect and its "this page is dynamic" signal are thrown errors too: a wide catch hides them.
- **Caching.** The answer now depends on the visitor: neither the 307 nor the 200 may be stored by a shared cache.
- **Not a gate.** This check protects nothing; `/businesses` still checks for itself. The 404 and error pages do not depend on `/` being static: they only link to it.
- Read: `apps/web/README.md` (the frames, the account entries, the proxy), `docs/process/gotchas.md` (loading boundaries), `docs/design/README.md` (T217 sign-in frame; no canvas for the home page, and its look
  does not change), `docs/runbooks/cloud-sessions.md`, `docs/references/web-i18n-rtl.md`.

### Questions for the owner
None.

### Owner approval
Needed: yes (`security`) · Given on: 2026-12-31 (T228-1), to merge after #211 and #213.

---

## Build log — written by `builder`

**Built (steps 1, 2).** `/` and `/en` check the session in `(shell)/layout.tsx`: signed in is a 307 to the list, everyone
else gets the welcome page. The screen is "הגדרות המזכירה" in `he.json`, comments and the docs of step 2.

**A regression found and fixed on the way.** With `/[locale]` rendered per request, Next no longer applies `dynamicParams = false`
to it, so a missing one-segment file (`/robots.txt`, `/favicon.ico`) got Next's bare 404 shell instead of ours. An `afterFiles`
rewrite in `next.config.ts` sends such a path where no route matches (`global-not-found`); it exports `STATIC_FILE` from
`proxy-paths.ts`. Outside the brief's files; `proxy.ts` is unchanged (AC 9). `urls: a missing file at the root ...` failed without it.

**Deviations.** `header-frame.test.tsx` (not in Files): the home layout is async and reads the session, so its two cases
moved to `(shell)/layout.test.tsx` with the same assertions. Added the missing-file test to `urls.spec.ts`.

**Results.** Unit tests red first (redirect; name). `pnpm --dir apps/web test`: `186 passed`, `5330 passed`. `make typecheck`:
exit 0. eslint and prettier on changed files: exit 0. `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off urls.spec.ts statuses.spec.ts
receptionist-settings.spec.ts'`: `45 passed`, `1 failed` (the test above); later edits are comments and README only.
The browser tests were not run against the old code.

**Not done.** Step 3 (after #211, #213). `docs/design/README.md` also splits the old name over two lines (about line 85,
"הגדרות" / "מזכירה"), which the AC 1 grep does not find. AC 6 in the browser is the verifier's.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `tests/e2e/urls.spec.ts:96` | The comment credits `dynamicParams = false`; since T228 the rewrite does it | Read beside `next.config.ts` | fixed in 0b54c33 |
| 2 | minor | `docs/references/web-i18n-rtl.md:65`, `docs/process/gotchas.md:156` | Both say `dynamicParams = false` covers `/robots.txt` | Read beside `[locale]/layout.tsx` | first fixed in 0b54c33; second not fixed: guarded, told to the coordinator |
| 3 | minor | `docs/process/testing.md:457` | Says the home page is still prerendered | `grep "still prerendered"` | not fixed: guarded, told to the coordinator |

Verdict: ready (steps 1 and 2).

### Security — `security-reviewer`

No findings.

Verdict: ready. 14 forged or broken cookies got the welcome page; foreign `Host`, `X-Forwarded-Host` and `next` do not move the redirect; every answer is `private, no-store`.

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `he.json:521,593,1287,1923` | Four of the six renamed strings can go back to the old name unnoticed | Put the old name back: 877 tests passed | fixed in 0b54c33 |
| 2 | minor | `tests/e2e/statuses.spec.ts` | An expired access token with a good refresh token is untested on `/` | Drop the refreshed cookies from the redirect: nothing goes red | fixed in 0b54c33 |

Verdict: ready.

### UI/UX — `ux-reviewer`

No findings.

Verdict: ready. Seen in Hebrew at 390 and 1280 and in English: sidebar, heading, tab title, publish and setup links; nothing clipped.

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

Setup: HEAD 55c0717, local stack, `make build` (exit 0, `ƒ /[locale]`), then `next start` on 3111 (API on 8111, no model key), 3112
(`SUPABASE_URL=http://127.0.0.1:9`) and 3113 (`API_BASE_URL` a stub that answers 401). Real Chrome through a Playwright script; a new
local account and business made by signing up. No model call. Screenshots: `tasks/evidence/T228/` (six).

AC 1: not met, open until step 3. `grep -rn "הגדרות מזכירה" apps docs --include=*.json --include=*.ts --include=*.tsx --include=*.md`, file:line outside the allowed files:
```
apps/web/src/messages.test.ts:546
docs/design/README.md:192
docs/design/README.md:260
docs/design/README.md:312
docs/runbooks/setup-agent.md:47
docs/runbooks/setup-agent.md:75
docs/runbooks/book-in-playground.md:38
```
`messages.test.ts:546` is the test that looks for the old name. It is not one of step 3's three docs, so after step 3 the grep will still find it
unless that line is changed or AC 1 allows it. The name split over two lines in `docs/design/README.md` (build log) is not found by this grep.

AC 2: met. `/businesses/<id>/receptionist`, sidebar, tab title, h1; then the links on פרסום (handoff switched off through the API) and the setup's last step, one of each followed:
```
AC2 he sidebar="הגדרות המזכירה" title="הגדרות המזכירה – AI Business OS" h1="הגדרות המזכירה" dir=rtl
AC2 en sidebar="Receptionist settings" title="Receptionist settings – AI Business OS" h1="Receptionist settings" dir=ltr
AC2 he publish links: ["להגדרות המזכירה"] -> ["/businesses/<id>/receptionist#receptionist-permissions"]
AC2 he setup links: ["בהגדרות המזכירה: ״תארו את המזכירה שאתם רוצים״","בהגדרות המזכירה: ״תארו את המזכירה שאתם רוצים״","בהגדרות המזכירה: ״תארו את המזכירה שאתם רוצים״","הגדרות המזכירה"]
AC2 en setup links: ["In Receptionist settings: “Describe the receptionist you want”","In Receptionist settings: “Describe the receptionist you want”","In Receptionist settings: “Describe the receptionist you want”","Receptionist settings"]
AC2 he setup link opens h1="הגדרות המזכירה"
```
(The hrefs that followed `->` on the setup lines are left off.) At 390px, he and en: no sideways scroll. The sixth string, the section
name in the list of unpublished changes, was not seen on screen (it needs a published version); the unit test of `messages.test.ts` covers it in CI.

AC 3: met. Request with `maxRedirects: 0`, then the browser:
```
AC3 GET / -> 307 location=/businesses cache-control=private, no-cache, no-store, max-age=0, must-revalidate
AC3 GET /en -> 307 location=/en/businesses cache-control=private, no-cache, no-store, max-age=0, must-revalidate
AC3 browser /: 307 / -> 200 /businesses; h1=העסקים שלי
AC3 browser /en: 307 /en -> 200 /en/businesses; h1=My businesses
```

AC 4: met. A browser with no cookie:
```
AC4 /: 200 / h1="ברוכים הבאים" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 180ms
AC4 /en: 200 /en h1="Welcome" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 155ms
```

AC 5: met. The real cookie name with a garbage value; then the real session with `expires_at` in the past and a refresh token Auth refuses:
```
AC5 garbage /: 200 / h1="ברוכים הבאים" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 197ms
AC5 garbage /en: 200 /en h1="Welcome" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 145ms
AC5 expired+refused /: 200 / h1="ברוכים הבאים" signIn=1 signUp=1 cache="private, no-cache, no-store, must-revalidate, max-age=0" prerender=absent 214ms
AC5 expired+refused /en: 200 /en h1="Welcome" signIn=1 signUp=1 cache="private, no-cache, no-store, must-revalidate, max-age=0" prerender=absent 163ms
```

AC 6: met. Port 3112, Auth on a closed port. The expired cookie waits about one 4000 ms deadline (`AUTH_DEADLINE_MS`), once, not twice:
```
AC6 expired /: 200 / h1="ברוכים הבאים" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 4206ms
AC6 expired /en: 200 /en h1="Welcome" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 4174ms
AC6 live cookie /: 200 / h1="ברוכים הבאים" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 171ms
AC6 no cookie /: 200 / h1="ברוכים הבאים" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 175ms
```

AC 7: met, end to end. Port 3113, a session the web accepts and an API that answers 401:
```
AC7 /: 307 / -> 200 /businesses -> 200 /sign-in?next=%2Fbusinesses | ends /sign-in?next=%2Fbusinesses form=1 h1="התחברות לחשבון"
AC7 /en: 307 /en -> 200 /en/businesses -> 200 /en/sign-in?next=%2Fbusinesses | ends /en/sign-in?next=%2Fbusinesses form=1 h1="Sign in to your account"
```

AC 8: met. "התנתקות" in the sidebar, then the same browser:
```
AC8 after sign-out at /sign-in session cookies left: 0
AC8 /: 200 / h1="ברוכים הבאים" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 157ms
AC8 /en: 200 /en h1="Welcome" signIn=1 signUp=1 cache="private, no-cache, no-store, max-age=0, must-revalidate" prerender=absent 199ms
```

AC 9: met. `git diff origin/main...HEAD --stat -- apps/web/src/proxy.ts supabase apps/api .github scripts docs/process` printed nothing.

Beyond the brief:
```
X1 signed in /he -> /businesses
X1 signed in /en/ -> /en/businesses
X1 signed in /?utm_source=whatsapp -> /businesses
X1 click home link on the 404 -> /businesses
X1 then Back -> /nope-page
X2 sign in again while API refuses: documents=0 ends /sign-in?next=%2Fbusinesses form=1
X3 second tab, opens / after sign-out: / ברוכים הבאים
```
X2: with the API still refusing, signing in again stays on the sign-in form. No loop, and no message says why.

Definition of done, not met at this check: AC 1 (step 3); CI on 55c0717 still running (4 of the gate legs green, the rest and `e2e` in
progress, so `verify` and `make e2e` are unverified); docs made untrue and left as they are (`docs/process/gotchas.md:156`, `testing.md:457`,
review rows 2 and 3); `done`, spend and the Outcome section not filled. Not applicable: `schema`, `ai`, new screen states.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
