---
id: T018
title: Web follow-ups from T015
group: phase-0
track:
tags: ui
depends: T015
touches:
status: done
lane:
branch: task/T018-web-followups
pr: 16
done: 2026-11-28
waits:
spend:
---
# T018 — Web follow-ups from T015: control characters in the path get the 404 page; one name for the locale header

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `ui` |
| Depends on | T015 |
| Branch | `task/T018-web-followups` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
A URL whose path decodes to a control character (`/%00`, `/%0A`, `/a%09b`) gets the localized
not-found page (404, right `lang`/`dir`) instead of the home page with 200 or a different page.
And `global-not-found.tsx` reads the locale header through the `LOCALE_HEADER` constant, so the
name is in one place. This closes the last known gap in T015's "every unknown URL gets the
localized 404" behaviour of the Phase 0 web skeleton.

### What the planner found (unit-level reasoning on `main`; the builder confirms with curl)
- `decodeURI` decodes `%00`–`%1F` and `%7F` (they are not reserved), so `malformedPathRewrite`
  returns null and next-intl handles the path.
- next-intl decodes the path and builds its rewrite target with `new URL(target, request.url)`
  (`node_modules/next-intl/dist/esm/development/middleware/middleware.js`, `next()`). The WHATWG
  URL parser then **removes** C0 controls and spaces at the ends of the input and **removes tab,
  LF and CR anywhere**. It percent-encodes the other controls. Checked with `node -e`:
  `"/he/\0"` gives `/he/`, `"/he/a\nb"` gives `/he/ab`, `"/he/a\0b"` gives `/he/a%00b`,
  `"/he/\x7f"` gives `/he/%7F`, `"/he/a "` gives `/he/a`.
- So today, predicted: `/%00`, `/%0A`, `/%0D`, `/%09`, `/%1F` answer 200 with the Hebrew home
  (the orchestrator saw `x-middleware-rewrite: /he/` for `/%00`); `/en/%00` answers 200 with the
  English home; `/a%09b` is served as `/ab` (a 404 today only because `/ab` is not a route; once
  `/en/orders` exists, `/en/ord%09ers` would serve it). `/a%00b`, `/%7F` and `/%C2%80` reach a
  percent-encoded target and are already 404.
- The aliasing (`/a%09b` served as `/ab`) is the real problem: two different URLs reach the same
  page, so a future path check in the proxy (T007 adds code there) could be passed with one
  spelling and not the other.

### Decisions (planner)
1. **404, by the same rewrite as `/%ZZ`.** A path whose `decodeURI` result contains a character
   of Unicode general category `Cc` is treated like an undecodable path: same locale rule (raw
   first segment), same `/he/` or `/en/` prefix, every `%` escaped as `%25` (so `/%00` rewrites
   to `/he/%2500`, `/en/%00` to `/en/%2500`). The target then holds no control character, so the
   URL parser cannot strip anything from it. No new function, no new strings: `malformedPathRewrite`
   gets one more condition and its comment says what "malformed" now means.
2. **The set is `\p{Cc}`: U+0000–U+001F, U+007F, U+0080–U+009F.** No path in this app has a
   reason to contain any of them. C0 is where the parser strips; `%09`, `%0A` and `%0D` belong
   because they are stripped *anywhere* in the path (the aliasing case) and CR/LF in a path is also
   a log-forging hazard. DEL and C1 are 404 today only because the parser happens to encode them;
   including them makes the rule "no control characters" rather than "whatever the parser
   strips", and `\p{Cc}` is one well-defined class with the `u` flag.
   Rejected: only `%00` (leaves `/%0A` and `/a%09b`); an explicit list of the parser's strip set
   (ties the rule to parser internals and still leaves DEL/C1 as accidents).
   Not included: space U+0020 (printable, legitimate in a path; see Open questions) and format
   characters (`Cf`: RLM U+200F, bidi overrides U+202E, ZWJ). RLM can occur in Hebrew text, so
   rejecting `Cf` is a product decision, not a follow-up fix.
3. **`global-not-found.tsx` imports `LOCALE_HEADER` from `../proxy-paths`.** `proxy-paths.ts`
   only imports `i18n/locale` and `i18n/routing`, which are server-safe. The comment above the
   constant drops the "(as `x-next-intl-locale`)" duplication note.

### In scope
- `malformedPathRewrite` in `apps/web/src/proxy-paths.ts`: the control-character condition and
  its comment; the `LOCALE_HEADER` comment.
- `apps/web/src/app/global-not-found.tsx`: import and use `LOCALE_HEADER`.
- Unit tests in `proxy-paths.test.ts` and `proxy.test.ts`.
- One line in `apps/web/README.md` ("Routing details worth knowing", step 1).
- *(Orchestrator edit: this session owns `apps/web` only.)* The Gotchas line for
  `docs/references/web-i18n-rtl.md` (next-intl's rewrite goes through the WHATWG URL parser,
  which strips C0 at the ends and tab/LF/CR anywhere) is **proposed** in the Outcome draft, not
  edited here.
- Curl evidence and four screenshots under `tasks/evidence/T018/`.

### Out of scope
- Trailing spaces (`/a%20` served as `/a`, `/%20` as the home page) and `Cf` characters: see
  Open questions; do not change them.
- Control characters in the query string (`/?x=%00`): the proxy looks at the path only.
- Any change to the not-found page, its strings, the matcher, the static-file step, or next-intl.
- Renaming `malformedPathRewrite`, moving `LOCALE_HEADER` elsewhere, or editing the
  `x-next-intl-locale` mention in the comment in `i18n/locale.ts`.
- Raw (unencoded) control characters in the request line: Node's HTTP parser rejects them before
  the proxy runs. Record what `curl` gets only if it is easy; not a criterion.

### Acceptance criteria
1. **Unit, rewrite cases (fail on `main` today).** In `proxy-paths.test.ts`,
   `malformedPathRewrite` returns these `{ locale, pathname }`: `/%00` → `he`, `/he/%2500`;
   `/he/%00` → `he`, `/he/%2500`; `/en/%00` → `en`, `/en/%2500`; `/a%00b` → `he`,
   `/he/a%2500b`; `/%0A` → `he`, `/he/%250A`; `/%0D`, `/%09`, `/%1F` likewise; `/a%09b` → `he`,
   `/he/a%2509b`; `/en/a%0Ab` → `en`, `/en/a%250Ab`; `/%7F` → `he`, `/he/%257F`; `/%C2%80` and
   `/%C2%9F` → `he` with every `%` escaped. The build log shows these cases failing before the
   fix (paste the vitest summary line).
2. **Unit, the target survives the URL parser.** For every case in AC 1,
   `new URL(result.pathname, "http://127.0.0.1:3000")` has host `127.0.0.1:3000` and its
   `pathname` equals `result.pathname` exactly (nothing stripped or re-encoded).
3. **Unit, unchanged paths.** `malformedPathRewrite` still returns null for `/`, `/en`, `/%D7%90`,
   `/a%25b`, `/users/jane.doe`, `/en/orders`, and also for `/%2500` (decodes to the text `%00`, no
   control character), `/%20` and `/%E2%80%8F` (RLM; decision 2). Every existing case in the file
   still passes unchanged.
4. **Unit, proxy function (fail on `main` today).** In `proxy.test.ts`: `/%00` gives an
   `x-middleware-rewrite` ending in `/he/%2500`, `x-middleware-request-x-next-intl-locale: he`,
   and next-intl is not called; `/en/%00` gives `/en/%2500` and `en`; `/%00` sent with a client
   header `x-next-intl-locale: en` still gives `he`.
5. **One name for the header.** `grep -rn 'x-next-intl-locale' apps/web/src --include='*.ts' --include='*.tsx' | grep -v '\.test\.'`
   shows the string only in `proxy-paths.ts` (the constant) and the comment in `i18n/locale.ts`;
   `global-not-found.tsx` uses `LOCALE_HEADER`. `curl -s -H 'x-next-intl-locale: en' /robots.txt`
   still gives `<html lang="he" dir="rtl">` and `/en/x.json` still gives English (the header still
   works after the import change).
6. **Before, on `main`.** The build log records, on `next start`, status and `<html>` tag for
   `/%00`, `/en/%00`, `/a%00b`, `/%0A`, `/a%09b`, `/%7F`, `/%20` before the change, so the
   predictions above are confirmed or corrected.
7. **After, control-character paths, on `next dev` and `next start`.** `/%00`, `/he/%00`,
   `/a%00b`, `/%0A`, `/%0D`, `/%09`, `/a%09b`, `/%1F`, `/%7F`, `/%C2%80`: status 404,
   `<html lang="he" dir="rtl">`, the Hebrew not-found h1, no `location` header, `__next_error__`
   count 0. `/en/%00`, `/en/%0A`, `/en/a%09b`: the same with `<html lang="en" dir="ltr">` and the
   English h1.
8. **After, well-formed paths unchanged, on both servers.** `/` 200 Hebrew, `/en` 200 English,
   `/he` 307 to `/`; `/%D7%90`, `/a%25b`, `/users/jane.doe`, `/robots.txt`, `/%ZZ` 404 Hebrew;
   `/en/%ZZ` 404 English; `/%20` gives what AC 6 recorded on `main` (out of scope, not changed).
9. **Screens.** Screenshots of `/%00` (Hebrew, RTL) and `/en/%00` (English, LTR) at 1280 and
   390 px in `tasks/evidence/T018/`, looking the same as T015's `/en/%ZZ` page.
10. **No new strings.** `git diff main -- apps/web/messages` is empty.
11. **Docs match the code.** README step 1 names control characters next to `/%ZZ`; the
    reference-doc Gotchas line is written out, word for word, in the Outcome draft.
12. `make verify` passes; output pasted (SKIP stages are listed as skips, not passes).

### Files likely touched
- `apps/web/src/proxy-paths.ts`
- `apps/web/src/proxy-paths.test.ts`
- `apps/web/src/proxy.test.ts`
- `apps/web/src/app/global-not-found.tsx`
- `apps/web/README.md`
- `tasks/evidence/T018/` (new), `tasks/T018-web-followups.md` (build log)

### Test plan
- Unit (vitest, `apps/web`): AC 1–4 as `it.each` tables beside the existing ones. Run them on the
  unchanged code first and paste the failures.
- No integration, tenant, contract, replay or eval layer: no API, data or model change.
- E2E does not exist yet (T013); the curl checks in AC 5–8 and the screenshots in AC 9 stand in,
  on both `next dev` and `next start` (a production build: `pnpm --filter @aibos/web build`).
  Send the paths as typed; curl does not decode `%00`. Use `-w '%{http_code}'` for status.

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel"). `reviewer` always;
each specialist with one line of reason.

- `reviewer`: the brief met, the one-condition change kept simple, scope held (no `%20`, no `Cf`),
  docs matching the code.
- `ux-reviewer` (required by `ui`): the 404 page for the new path class in Hebrew RTL and English
  LTR at both widths, no new strings, no change to well-formed pages.
- `security-reviewer`: the diff changes request-path handling at the proxy, the public request
  edge (the table's "public endpoint"), and the bug is a normalization differential (`/a%09b`
  served as `/ab`) that a later path check in the proxy could be bypassed with. It should confirm
  the rewrite target stays on the origin and that no control character reaches the URL parser.
  Not tagged `security`, so no owner approval follows.
- Not proposed: `qa-reviewer` (no `schema`/`security`/`ai` tag, no new test layer or stage).

### Risks and invariants at stake
- **Over-matching.** A too-broad class would 404 real paths. Hebrew (`/%D7%90`), `%25`, and RLM
  must stay untouched (AC 3, AC 8).
- **The same-origin rewrite** from T015: the target must keep starting with `/he/` or `/en/`
  (AC 2; the existing `//evil.example` cases keep passing).
- **Hebrew RTL default, no hard-coded strings** (overview §6): the existing page and catalogues
  are reused; nothing new is written.
- **The header still reaches global-not-found** after the import change (AC 5).

### Read first
- `tasks/T015-web-edge-cases.md` (Decisions, the Security review, Verification "Extras" item 3)
- `apps/web/src/proxy.ts`, `apps/web/src/proxy-paths.ts`, both test files,
  `apps/web/src/app/global-not-found.tsx`
- `apps/web/README.md`, "Routing details worth knowing"
- `docs/references/web-i18n-rtl.md`, Gotchas
- `docs/process/testing.md`, `docs/process/definition_of_done.md` (`ui` lines)
- WHATWG URL Standard, "basic URL parser" (strips leading/trailing C0-or-space, removes ASCII tab
  or newline) — open it if you need to cite it; the `node -e` check above is the evidence.

### Open questions
Work can start; none of these blocks the task.
1. **Trailing spaces.** By the same parser rule, `/a%20` is served as `/a` and `/%20` as the home
   page (predicted; AC 6 records it). Space is not a control character and can be legitimate, so
   this brief leaves it. Should it 404 too? If yes, it is a new board row.
2. **Format characters (`Cf`).** Bidi overrides such as U+202E in a path are not rejected. RLM
   (U+200F) can appear in Hebrew text, so rejecting the class is a product call. Owner, or the
   security reviewer, may want a row.
3. **404 vs 400.** 400 is arguably the more exact status, but Next has no localized 400 page and
   T015 made undecodable paths 404 for the same reason; I see no reason 404 is wrong.

### Owner approval
Needed? No: tagged `ui` only, no scope change, no new strings, nothing paid. · Given on: —

---

## Build log — written by `builder`

### What was built
- `apps/web/src/proxy-paths.ts`: `malformedPathRewrite` now returns the rewrite for a path that
  cannot be decoded **or** whose `decodeURI` result matches `/\p{Cc}/u` (a small `isMalformed`
  helper holds the condition). Same locale rule, same `/he/` or `/en/` prefix, every `%` escaped, so
  `/%00` gives `/he/%2500`. Comment rewritten to say what "malformed" now means and why (the URL
  parser strips tab/LF/CR and C0 at the ends). The `LOCALE_HEADER` comment lost the duplicated name.
- `apps/web/src/app/global-not-found.tsx`: imports `LOCALE_HEADER` from `../proxy-paths` and uses it.
- `apps/web/src/proxy-paths.test.ts`: AC 1 and AC 2 as one 13-row table run twice (rewrite result;
  `new URL(...)` keeps host and pathname exactly), AC 3 rows added (`/%2500`, `/%20`, `/%E2%80%8F`).
- `apps/web/src/proxy.test.ts`: three tests (AC 4): `/%00`, `/en/%00`, `/%00` with a client `x-next-intl-locale: en`.
- `apps/web/README.md`: step 1 of "Routing details worth knowing" names control characters.
- `tasks/evidence/T018/`: unit before/after, curl before (start) and after (dev, start), grep, four screenshots.
- Commits: `bc7de11` (failing tests + before evidence), `aaced0c` (fix, header constant, README); the
  evidence files from the after runs are in the commit that follows this log.

### Decisions and deviations from the brief
- No deviation from the brief's decisions. The condition is `\p{Cc}` on the `decodeURI` result, as decided.
- AC 5 "after" check: `grep` shows `x-next-intl-locale` in `src/proxy-paths.ts:6` (constant) and
  `src/i18n/locale.ts:10` (comment) only; `curl -H 'x-next-intl-locale: en' /robots.txt` gives
  `<html lang="he" dir="rtl">` and `/en/x.json` gives `<html lang="en" dir="ltr">` on both servers.
- Screenshots: headless Chrome with `--window-size=390` renders a ~500 px layout (cropped), so 390 px
  was taken with CDP `Emulation.setDeviceMetricsOverride` (as T015 did); the script is not in the
  repo. Page `innerWidth` was 390 and `scrollWidth` 390 (no horizontal scroll). The pages look the
  same as T015's `/en/%ZZ` page: Hebrew RTL with the switch at the left, English LTR with it at the right.
- A first attempt to stop my `next start` with a broad `pkill` was refused by the harness; I stopped
  the servers by PID on ports 3118 and 3218 only. No other session's server was touched.

**AC 1/4 failing before the fix** (`tasks/evidence/T018/unit-before-fix.txt`, run on the unchanged
`proxy-paths.ts`): `Test Files  2 failed (2)` / `Tests  29 failed | 55 passed (84)` (26 in
`proxy-paths.test.ts`, 3 in `proxy.test.ts`). After: `Test Files  11 passed (11)` / `Tests  125 passed (125)`.

**AC 6 before, `next start`, unchanged code** (`curl-before-start.txt`; status, `<html>`, h1):
```
/%00    200 he/rtl  ברוכים הבאים   (home)
/en/%00 200 en/ltr  Welcome        (English home)
/a%00b  404 he/rtl  הדף לא נמצא
/%0A    200 he/rtl  ברוכים הבאים   (home)
/a%09b  404 he/rtl  הדף לא נמצא    (served as /ab, 404 only because /ab is no route)
/%7F    404 he/rtl  הדף לא נמצא
/%20    200 he/rtl  ברוכים הבאים   (home; out of scope, unchanged)
```
The planner's predictions are confirmed on all seven.

**AC 7/8 after** (`curl-after-dev.txt` on `next dev` :3118, `curl-after-start.txt` on a fresh
`next build` + `next start` :3218; identical results on both):
- `/%00 /he/%00 /a%00b /%0A /%0D /%09 /a%09b /%1F /%7F /%C2%80`: 404, `<html lang="he" dir="rtl">`,
  h1 `הדף לא נמצא`, no `location`, `__next_error__` 0.
- `/en/%00 /en/%0A /en/a%09b`: 404, `<html lang="en" dir="ltr">`, h1 `Page not found`, same otherwise.
- `/` 200 Hebrew; `/en` 200 English; `/he` 307 `location: /`; `/%D7%90 /a%25b /users/jane.doe
  /robots.txt /%ZZ` 404 Hebrew; `/en/%ZZ` 404 English; `/%20` 200 Hebrew home (as recorded on `main`);
  also `/%2500` and `/%E2%80%8F` 404 Hebrew (no such route; not rewritten, as AC 3 says).
- AC 10: `git diff main -- apps/web/messages` is empty (0 lines).

### `make verify` output
```
== doctor ==       doctor: all required tools present
== lint ==         All checks passed!
== typecheck ==    Success: no issues found in 34 source files
== test ==         158 passed (python); api-contracts 2 passed; ui 7 passed; apps/web 11 files, 125 tests passed
== secrets ==      no leaks found
== integration ==  8 passed
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check == in sync (openapi.json, src/schema.ts)
== LLM replay ==   SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```
The two SKIPs are skips, not passes (T009 and T104 deliver them).

### Fix pass
Review minors 1 and 2 and nit 3 fixed in one commit, behaviour unchanged: `proxy.ts` step 1 comment names
control-character paths; `proxy-paths.ts` comment and README step 1 now attribute the stripping to
next-intl's `sanitizePathname` (tab/LF/CR anywhere) and the URL parser in `new URL(...)` (C0 and spaces
at the ends), README text reflowed; the `/en/%00` proxy test asserts next-intl is not called; the
proposed Gotchas line below names both causes. `pnpm --filter @aibos/web test`: 11 files, 125 passed.
`make verify`: `RESULT: pass` (same two SKIPs, T009 and T104). Commit: the one titled "T018: fix pass" (its SHA is in the report; a commit cannot name itself).

### Not done / open questions
- Proposed Gotchas line for `docs/references/web-i18n-rtl.md` (not edited here; orchestrator pastes it
  into the Outcome draft), word for word:
  > next-intl's `sanitizePathname` removes tab, LF and CR anywhere in a decoded path, and the WHATWG URL parser in the `new URL(path, request.url)` it builds the rewrite target with strips C0 controls and spaces at the ends, so a path that decodes to a control character (`/a%09b`, `/%00`) is served as a different page (`/ab`, `/`) unless the proxy rejects it first; `proxy-paths.ts` rewrites any decoded path containing a `\p{Cc}` character to the localized 404.
- Open questions 1-3 of the brief (trailing spaces, `Cf` characters, 404 vs 400) are untouched; `/%20` still serves the home page as recorded.
- Not run: raw (unencoded) control characters in the request line (not a criterion).
- Not done: nothing in the acceptance criteria is left. Nothing pushed.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Checked at `5a46191` against `origin/main`: every AC against the diff, tests and evidence; re-ran
`npx vitest run` in `apps/web` (11 files, 125 passed) and `prettier --check` on the touched files
(clean); grep for `x-next-intl-locale` (AC 5: only `proxy-paths.ts:6` and the `i18n/locale.ts:10`
comment); read next-intl 4.16.2 `middleware.js` and `utils.js` (`decodePathname`, `sanitizePathname`)
to check the stated mechanism. The tests come before the fix (`bc7de11` then `aaced0c`); the
AC 1/2 table would fail if the class were narrowed to C0 (`/%7F`, `/%C2%80`, `/%C2%9F` rows) or the
decode check dropped. Our `decodeURI` and next-intl's `decodeURI(p.replace(/%25/g,'%2525'))` agree on
both "undecodable" and "contains Cc", so no path slips between the two. `/%2500` stays text `%00`
(no double decode). Scope held: no `%20`, no `Cf`, no messages, no new dependency or env var.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/web/src/proxy.ts:16-17` | The proxy's order-of-steps comment still says step 1 is only "A path that cannot be decoded (`/%ZZ`)". The code now also rewrites control-character paths there. The README and `proxy-paths.ts` were updated, this comment was not. It is the comment T007 will read before adding a path check to this function. CLAUDE.md: "If a doc and the code disagree, fix the doc." | Read `proxy.ts:15-17`, then `curl -s -o /dev/null -w '%{http_code}' 127.0.0.1:3000/%00` gives 404 by step 1, which the comment does not mention | fixed in 0654d14 |
| 2 | minor | `apps/web/src/proxy-paths.ts:38-41`; `apps/web/README.md:68-69`; proposed Gotchas line in the build log | The comment puts the removal of tab/LF/CR "anywhere" on the WHATWG URL parser inside `new URL(...)`. On this next-intl version, `sanitizePathname` (`node_modules/next-intl/dist/esm/development/middleware/utils.js:212`) removes them itself with `.replace(/[\t\n\r]/g, '')` before `new URL` runs. The URL parser only accounts for the C0/space stripping at the ends (`/%00` → `/he/`). The fix is right either way, but the Gotchas line is meant for `docs/references/`, which agents read in place of memory, so it should name both mechanisms. `sanitizePathname` also collapses `//` → `/` (see note 4). The README sentence "Next, which answers 400 … and its URL parser silently strips" also reads as if Next does the stripping. | `node -e` with next-intl's `sanitizePathname(decodeURI("/a%09b"))` gives `"/ab"` before any `new URL` call | fixed in 0654d14 |
| 3 | nit | `apps/web/src/proxy.test.ts:71-75` | The `/en/%00` test does not assert `expect(intl).not.toHaveBeenCalled()`, though the `/%00` test does. AC 4 requires it only for `/%00`, so this is a gap in symmetry only. | If the `/en` branch fell through to next-intl after setting headers, this test would not catch it | fixed in 0654d14 |
| 4 | note | next-intl `sanitizePathname` (not in this diff) | The same normalization differential that motivated this task still exists for repeated slashes: next-intl collapses `/+` → `/`, so `/en//orders` would be served as `/en/orders` once that route exists. Out of scope here. Raise it for the board alongside Open question 1 (trailing space) if T007's proxy path check is to be spelling-proof. | `node -e` with `sanitizePathname(decodeURI("/en//a"))` gives `"/en/a"` | no code change; proposed board row (Outcome) |

Verdict: ready for verification. 0 blocker, 0 major, 2 minor, 1 nit, 1 note. The minors are
comment/doc accuracy; worth fixing in the fix pass but not merge-blocking.

### Security — `security-reviewer`

Checked at `5a46191` (diff `origin/main..5a46191`). I read next-intl 4.16.2 `middleware.js` and
`utils.js` (`decodePathname`, `sanitizePathname`). I ran a throw-away vitest probe of
`malformedPathRewrite` (deleted afterwards, tree unchanged) and curl against a `next dev` I started
on 127.0.0.1:3418 (stopped by PID 11110 afterwards; its child is gone and the port is free).

- **The rewrite target stays on this origin.** I probed 24 paths, among them `/%00%2F%2Fevil.example`,
  `/%5C%00`, `/%2e%2e/%00`, `/en/%00/..%2F..%2Fx`, `/en%00` and `/he%00/x`. Each returns a pathname
  that starts with `/he/` or `/en/` and contains no `%XX` other than `%25XX`.
  `new URL(target, "http://127.0.0.1:3000")` keeps the host, and its pathname equals the target.
  The proxy sets only `pathname` on `new URL(request.url)`, so the host cannot change.
  `/%00` sent with `Host: evil.example`, `X-Forwarded-Host: evil.example` or
  `Forwarded: host=evil.example` is still a local Hebrew 404, and `evil` never appears in the server log.
- **No control character reaches next-intl or the URL parser.** Our `decodeURI` and next-intl's
  `decodeURI(p.replace(/%25/g,'%2525'))` throw on the same inputs and produce a `Cc` character on the
  same inputs. A `%25` only changes the literal text after it and never forms a new escape. Raw
  control characters, DEL, C1 (`\xc2\x85`) and a raw space in the request line get
  `HTTP/1.1 400 Bad Request` from Node before the proxy runs (tested with `nc`).
- **Double and mixed encodings.** `/%2500`, `/%252500` and `/%25%30%30` give null from the rewrite and
  a 404 from the server. next-intl keeps `%25`, so Next decodes them once to the text `%00` and no
  NUL comes out. Lower-case hex (`/%0a`, `/%c2%85`) is caught. Overlong and invalid UTF-8
  (`/%C0%80`, `/%C1%BF`, `/%E0%80%80`), surrogates (`/%ED%A0%80`), code points above U+10FFFF
  (`/%F4%90%80%80`) and IIS-style `%u0000` all make `decodeURI` throw. They are treated as malformed
  and get a 404.
- **The class `\p{Cc}` with the `u` flag is exactly U+0000–U+001F and U+007F–U+009F.** It is a
  single-character class, so there is no ReDoS risk. It does not over-match: Hebrew (`/%D7%90`), RLM
  and `%25` are untouched. It catches NEL (U+0085), the C1 newline.
- **No reflection.** The request path appears in the 404 HTML only inside Next's own RSC payload. It
  stays percent-encoded there (`"c":["","zzMARK%00%3Cb%3E"]`), so no raw control character, `<` or
  bidi character is written into the page.
- **Things left out on purpose.**
  - *Query string:* no risk. `request.nextUrl.search` is already serialized, so next-intl's
    `new URL` has nothing to strip. `/?x=%00` gives the home page with no aliasing.
  - *`Cf` characters (U+202E, U+FEFF) and U+2028:* the parser percent-encodes them and does not strip
    them, so they cause no aliasing. They get a 404 because no route matches. From a security point of
    view no board row is needed. Rejecting them stays a product call.
  - *Repeated slashes (Code note 4):* `/en//` and `/a//b` get Next's own 308 redirect to
    `/en/` and `/a/b` before the proxy runs. A raw `//` therefore never reaches `sanitizePathname`, and
    `decodeURI` does not decode `%2F` into a slash. I found no way to reach this differential today.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/web/src/proxy-paths.ts:24` (the rule); brief Open question 1 | A trailing space is the last thing the URL parser strips, and it gives the same aliasing this task closes for tab. The parser strips spaces only at the end of the whole input. So the result depends on whether a query string follows: `/%20` serves the Hebrew home and `/%20?x=1` is a 404; `/en/%20` serves the English home and `/en/%20?x=1` is a 404. Once a route such as `/en/orders` exists, `/en/orders%20` would serve it, but `/en/orders%20?a=1` would not. A spelling-based check in the proxy would see two different paths for one page. Nothing is exploitable today because the proxy checks no paths. My answer to Open question 1 is yes, open a row: add "decoded path ends in U+0020" to `isMalformed` (for example `/\p{Cc}\| $/u`). No route has a reason to end in a space. | On `next dev`: `curl -s -o /dev/null -w '%{http_code}' 127.0.0.1:3418/en/%20` gives 200 with h1 `Welcome`, and `.../en/%20?x=1` gives 404 | no code change; proposed board row (Outcome) |
| 2 | minor | `apps/web/src/proxy.ts:27` (`request.nextUrl.pathname`), with the T007 comment at `:20-24` | The brief's reason for this task is that a later path check in the proxy could be passed with another spelling. T018 closes only the control-character spellings. Percent-encoded unreserved characters still alias, and that is a much larger class. `request.nextUrl.pathname` stays `/%65n/orders`, while next-intl decodes it and rewrites to `/en/orders`. A check such as `pathname.startsWith("/en/orders")` on the raw pathname is therefore still bypassable after this change. Dot segments (`/x/%2e%2e/en`) are already resolved in `nextUrl`. Encoded letters are not, and should not be rejected, because RFC 3986 treats them as equivalent. No code change is needed here. Carry this into T007's brief next to T015 Security #2: any path-based decision in the proxy must use the same decoded and sanitized form next-intl uses, or the rewrite target, never the raw `request.nextUrl.pathname`. The real gate stays the server-side session check. | `curl -s 127.0.0.1:3418/%65n` gives 200 `<html lang="en" dir="ltr">` with h1 `Welcome`. `new NextRequest("http://127.0.0.1:3418/%65n/orders").nextUrl.pathname` gives `"/%65n/orders"` | no code change; proposed line for T007 brief (Outcome) |

Verdict: ready. 0 blocker, 0 major, 2 minor, 0 nit. The change does what it claims. The rewrite
target always stays on this origin, and no control character reaches next-intl or the URL parser,
whatever the encoding. Neither minor needs a code change in T018. #1 is a new board row (answers Open
question 1). #2 is a line for T007's brief.

### UI/UX — `ux-reviewer`

Checked at `5a46191` on a dev server I started (`next dev`, 127.0.0.1:3318, stopped by PID after): `/%00`,
`/%0A`, `/%C2%80`, `/a%09b` (Hebrew) and `/en/%00`, `/en/a%09b` (English) all answer 404 with the
not-found page; `<html lang dir>` is `he`/`rtl` and `en`/`ltr` as the URL asks. In the browser pane at
390 px: `/en/a%09b` has `innerWidth` 390 and `scrollWidth` 390 (no horizontal scroll); `/%0A` Tab
reaches the language switch with a visible focus ring. Both links on the page are 44 px tall (tap size
fine). Language switch points to `/en` (from Hebrew) and the Home button to `/`; neither carries the
control character. The builder's four screenshots in `tasks/evidence/T018/` match what I saw, and look
the same as T015's `/en/%ZZ` page (Hebrew: brand and text start at the right, switch at the left;
English: mirrored). `git diff origin/main..5a46191 -- apps/web/messages` is empty: no string added or
changed; the page reuses `NotFound.*`, `Header.productName` and `LocaleSwitch.names`. Well-formed
pages (`/`, `/en`, `/he` 307, `/%ZZ`, `/en/%ZZ`, `/%D7%90`) are unchanged per `curl-after-start.txt`;
I re-ran the control-character and `/%20` paths on dev myself.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | note | `apps/web/src/proxy-paths.ts:23` (rule); brief Open question 1 | `/%20` (and `/a%20`) still show the Hebrew home page with 200, so one URL spelling shows a real page while its neighbours show the 404 page. Out of scope by the brief and recorded by the builder; noted here only because it is the same class of "odd URL, valid-looking page" a visitor or a pasted-link user can hit. No change needed in this task. | `curl -s -o /dev/null -w '%{http_code}' --path-as-is http://127.0.0.1:3318/%20` gives 200 | no change (out of scope; same row as Security #1) |
| 2 | nit | `apps/web/src/app/global-not-found.tsx:25-45` (unchanged by this diff, from T015) | Keyboard order on the not-found page in Hebrew: the first Tab stop is the language switch (visually at the left, DOM first), the second is the Home button (visually at the right), so focus jumps across the page against the RTL reading order. Not caused by T018. | Open `/%00` at 1280 px, press Tab twice | no change (T015 code); proposed line for T013 brief (Outcome) |

Hebrew wording: no text changed in this task, so nothing to approve. The existing Hebrew not-found
copy is the owner's call from T015.

Verdict: ready. 0 blocker, 0 major, 0 minor, 1 note, 1 nit. Nothing needs a fix before merge.

---

## Verification — written by `verifier`

Run at `e7b9401`, Node 24.22.3, by the verifier from scratch (own servers: `next dev` :3518, fresh
`rm -rf .next && next build` + `next start` :3618; both stopped by PID, ports confirmed free).
Evidence files: `tasks/evidence/T018/verify-curl-dev.txt`, `verify-curl-start.txt`,
`verify-make-verify-summary.txt`.

| AC | Result | What I ran and saw |
|---|---|---|
| 1 | pass | `cd apps/web && pnpm exec vitest run`: `Test Files 11 passed (11)`, `Tests 125 passed (125)`. Fail-before: I swapped in `git show main:apps/web/src/proxy-paths.ts`, ran `vitest run src/proxy-paths.test.ts src/proxy.test.ts`: `Test Files 2 failed (2)`, `Tests 29 failed \| 55 passed (84)`; restored with `git checkout` (tree clean). |
| 2 | pass | Same run; the AC 2 `new URL(...)` table is part of the 125 passing tests (and part of the 29 that fail on `main`). |
| 3 | pass | Same run (unchanged-path rows pass). Live: `/%2500`, `/%20`, `/%E2%80%8F` not rewritten (see AC 8). |
| 4 | pass | Same run; `proxy.test.ts` rows pass. Live: `curl -D - /%00` on dev gives `HTTP/1.1 404`, `x-middleware-rewrite: /he/%2500`. |
| 5 | pass | `grep -rn 'x-next-intl-locale' apps/web/src --include='*.ts' --include='*.tsx' \| grep -v '\.test\.'`: only `proxy-paths.ts:6` (constant) and `i18n/locale.ts:10` (comment). `global-not-found.tsx` imports `LOCALE_HEADER`. `curl -H 'x-next-intl-locale: en' /robots.txt` gives `<html lang="he" dir="rtl">`, `/en/x.json` gives `<html lang="en" dir="ltr">`, on both dev and start. |
| 6 | pass (from committed evidence) | `tasks/evidence/T018/curl-before-start.txt`: `/%00` 200 Hebrew home, `/en/%00` 200 English home, `/a%00b` 404, `/%0A` 200 home, `/a%09b` 404, `/%7F` 404, `/%20` 200 home. I did not rebuild `origin/main`; the fail-before unit run above independently confirms the old code does not handle the new cases. |
| 7 | pass | `chk.sh` (curl `--path-as-is`, status, `<html>`, h1, `location`, `__next_error__` count) on dev and start: `/%00 /he/%00 /a%00b /%0A /%0D /%09 /a%09b /%1F /%7F /%C2%80` all `404 \| <html lang="he" dir="rtl"> \| h1=[הדף לא נמצא] \| loc=[] \| next_error=0`; `/en/%00 /en/%0A /en/a%09b` all `404 \| <html lang="en" dir="ltr"> \| h1=[Page not found] \| loc=[] \| next_error=0`. `diff` of dev and start outputs: identical. |
| 8 | pass | Both servers: `/` 200 he, `/en` 200 en, `/he` 307 `location: /`; `/%D7%90 /a%25b /users/jane.doe /robots.txt /%ZZ` 404 he; `/en/%ZZ` 404 en; `/%20` 200 Hebrew home (matches AC 6 on `main`); `/%2500 /%E2%80%8F` 404 he (no such route, not rewritten). |
| 9 | pass | Committed 1280 px screenshots `he-/en-control-not-found-1280.png` viewed: Hebrew RTL (switch left, content right) and English LTR, same layout as T015's page. Fresh check in the browser pane at 390 px on dev: `/%00` gives lang `he`, dir `rtl`, h1 `הדף לא נמצא`, status 404, innerWidth 390 = scrollWidth 390 (no horizontal scroll), screenshot seen; `/en/%00` gives lang `en`, dir `ltr`, h1 `Page not found`, 390 = 390, links `/` (עברית) and `/en` (Back to home). The 390 px committed PNGs were not re-viewed. |
| 10 | pass | `git diff main -- apps/web/messages \| wc -l` gives `0`. |
| 11 | pass | `apps/web/README.md` lines 64-70 name control characters beside `/%ZZ` and the two mechanisms; the Gotchas line is written out in the build log (line ~273) with the review-fixed wording. `docs/references/web-i18n-rtl.md` is intentionally not edited here (orchestrator pastes it). |
| 12 | pass | `make verify`, summary below. |

**`make verify`** (full output in the run; stage summary):
```
== doctor ==        doctor: all required tools present
== lint ==          All checks passed!
== typecheck ==     (clean, no errors)
== test ==          api 158 passed; api-contracts 2 passed; ui 7 passed; web 11 files / 125 tests passed
== secrets ==       gitleaks: 47 commits scanned, no leaks found
== integration ==   8 passed
== tenant isolation ==  SKIP - not implemented yet, delivered by T009
== contract-check == in sync (openapi.json, src/schema.ts)
== LLM replay ==    SKIP - not implemented yet, delivered by T104
RESULT: pass
```
The two SKIPs are skips, not passes. The stack was already up; I did not run `make up/down` or touch the DB.

**Two things the brief did not list** (dev server, curl `--path-as-is`):
1. Odd combinations: `/%0a%0d`, `/%00?x=1`, `/%2F%00`, `/%2e%2e/%00`, `/en/%C2%9F`, overlong UTF-8 `/%C0%80`: all 404, none redirect, none reach the home page.
2. `/en/%E2%80%8F` (RLM): 404 (no such route, as designed: `Cf` is not rewritten). Also the language switch on `/en/%00` links to `/` and "Back to home" to `/en`, both valid.

Scope note: `git diff main --stat` also shows `apps/web/src/proxy.ts` (a 5-line comment-only edit for step 1). It is not in the brief's "Files likely touched" list but is the doc comment for the same behaviour; not a code change.

**Unverified:** AC 6 was not re-run on a fresh `main` build (relied on the committed curl output plus the fail-before unit run). The 390 px committed screenshots were replaced by a live browser check rather than re-viewed.

Definition-of-done lines not met: none from the verifier's side. Still open by design (not the verifier's lines): the review-panel and PR/merge/board/Outcome lines, and the `docs/references/web-i18n-rtl.md` Gotchas edit, which the orchestrator makes. `ui` lines: RTL/English, phone/desktop, screenshots, no new strings, no new empty/loading/error state needed (reused 404 page) are met; `ux-reviewer` ran in the review panel (see Review section).

---

## Outcome — written by the orchestrator

Draft by the T018 task session. The orchestrator owns `tasks/BOARD.md` and `HANDOFF.md`, merges
and fills "Merged as".

- Merged as: pull request #16, squash-merged by the orchestrator after `origin/main` (T005 CI,
  branch-protection docs) was merged in, with `make verify` and a green `pull_request` run on the
  final head. Orchestrator applied: row **T024** (renumbered from the proposed T019, which T011
  took), the T007 and T013 row additions, and the `web-i18n-rtl.md` Gotchas line.
- Follow-up tasks created — **proposed**, not yet on the board (next free Phase 0 ID was T019 when
  this was written; renumber if taken):
  - Proposed row (Security #1, Code note 4, brief Open question 1):
    `| T019 | Web: one URL, one page — a decoded path that ends in a space (\`/en/%20\` serves the English home, \`/en/%20?x=1\` is 404) and repeated slashes collapsed by next-intl (\`/en//a\` → \`/en/a\`; check first whether Next's own 308 already covers it) get the localized 404 like control characters | \`ui\` | T018 | \`apps/web\` | todo |`
  - Into **T007's brief** (no new row), next to T015 Security #2 (Security #2 here): any path-based
    decision in the proxy must use the same decoded and sanitized form next-intl uses, or the
    rewrite target, never the raw `request.nextUrl.pathname` — `/%65n/orders` is served as
    `/en/orders` while `nextUrl.pathname` stays `/%65n/orders`. The server-side session check stays
    the real gate.
  - Into **T013's brief** (no new row; UI/UX nit 2): on the Hebrew not-found page the first Tab
    stop is the language switch (visually left), then Home (visually right); decide whether that
    order is acceptable in RTL when the Playwright focus check is written.
  - Not proposed: rejecting `Cf` characters (bidi overrides, RLM) — security found no aliasing (the
    parser encodes them), so it is a product call for the owner only if wanted (brief Open
    question 2). 404 vs 400: kept 404 (brief Open question 3).
- Proposed `docs/references/web-i18n-rtl.md` Gotchas line (this session owns `apps/web` only), word
  for word:
  > next-intl's `sanitizePathname` removes tab, LF and CR anywhere in a decoded path, and the WHATWG URL parser in the `new URL(path, request.url)` it builds the rewrite target with strips C0 controls and spaces at the ends, so a path that decodes to a control character (`/a%09b`, `/%00`) is served as a different page (`/ab`, `/`) unless the proxy rejects it first; `proxy-paths.ts` rewrites any decoded path containing a `\p{Cc}` character to the localized 404.
- Proposed `HANDOFF.md` line:
  - T018 done: a URL whose path decodes to a control character (`/%00`, `/%0A`, `/a%09b`, DEL, C1)
    gets the localized not-found page (404, right `lang`/`dir`) instead of the home page with 200
    or a different page; `global-not-found.tsx` reads the locale header through `LOCALE_HEADER`.
    Still open: trailing-space and repeated-slash aliasing (proposed T019).
- Docs, rules or skills changed because of what we learned: `apps/web/README.md` ("Routing details
  worth knowing", step 1); comments in `proxy.ts` and `proxy-paths.ts`. The reference-doc Gotchas
  line above is proposed, not applied.
