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

### Not done / open questions
- Proposed Gotchas line for `docs/references/web-i18n-rtl.md` (not edited here; orchestrator pastes it
  into the Outcome draft), word for word:
  > next-intl builds its rewrite target with `new URL(path, request.url)`, and the WHATWG URL parser strips tab, LF and CR anywhere in the path and C0 controls and spaces at its ends, so a path that decodes to one (`/a%09b`, `/%00`) is served as a different page (`/ab`, `/`) unless the proxy rejects it first; `proxy-paths.ts` rewrites any decoded path containing a `\p{Cc}` character to the localized 404.
- Open questions 1-3 of the brief (trailing spaces, `Cf` characters, 404 vs 400) are untouched; `/%20` still serves the home page as recorded.
- Not run: raw (unencoded) control characters in the request line (not a criterion).
- Not done: nothing in the acceptance criteria is left. Nothing pushed.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:
