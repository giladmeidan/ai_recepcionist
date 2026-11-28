# T024 — Web: one URL, one page — a path that ends in a space gets the localized 404; repeated slashes confirmed redirected

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `ui` |
| Depends on | T018 |
| Branch | `task/T024-one-url-one-page` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
Every spelling of a URL either redirects to the canonical URL or gets the localized not-found
page (404, right `lang`/`dir`). No second spelling may serve a page. Two cases are left after
T018. A decoded path that ends in a space (`/en/%20`, `/en/sign-in%20`) is today served as the
page without the space. Repeated slashes (`/en//a`) are collapsed by next-intl; this task checks,
with curl, that Next's own 308 already handles them. The proxy's path rules have to give one
answer per page before T046 and later tasks add pages and path checks. This closes the
"every unknown URL gets the localized 404" behaviour of the Phase 0 web skeleton (T015, T018).
Origin: T018 Security #1, Code note 4 and brief Open question 1 (`tasks/T018-web-followups.md`,
Review and Outcome).

### What the planner found (source reading and `node -e`; the builder confirms with curl)
Versions read: `next` 16.4.6 and `next-intl` 4.16.2 (the main checkout's installed copies; this
worktree has no `node_modules` until `make setup`).

**Trailing space: real aliasing.**
- next-intl's middleware (`next-intl/dist/esm/development/middleware/middleware.js`) decodes the
  path with `decodeURI` (keeping `%25`), runs `sanitizePathname` and builds its rewrite target with
  `new URL(internalHref, request.url)`. The WHATWG URL parser strips leading and trailing
  "C0 control or space" from the **whole input**. Only U+0020 is a space there (C0 is already
  T018's rule). When no query string follows, a trailing space is the end of the input, so it is
  stripped. When a query string follows, the space is percent-encoded and kept. Checked with
  `node -e`:
  - `new URL("/en/ ", base).pathname` gives `/en/`
  - `"/en/a "` gives `/en/a`, and `"/en/a  "` gives `/en/a`
  - `"/en/a ?x=1"` gives `/en/a%20`
  - a space mid-path is kept: `"/en/a /b"` gives `/en/a%20/b`, `"/ en"` gives `/%20en`
- Other "whitespace" is **not** stripped. It is percent-encoded and kept, so there is no aliasing:
  NBSP U+00A0 gives `%C2%A0`, U+2028 gives `%E2%80%A8`, U+3000 gives `%E3%80%80`, BOM U+FEFF gives
  `%EF%BB%BF`. Nothing in the chain calls `.trim()`. VT and FF (`%0B`, `%0C`) are stripped, but
  they are `Cc` and T018 already sends them to the 404.
- next-intl's `getNormalizedPathname` / `normalizeTrailingSlash` remove one trailing slash before
  the target is built. So `/en/a%20/`, if it ever reached next-intl, would become `/en/a ` and be
  stripped too. Today Next's own trailing-slash 308 (below) catches it first.
- Predicted on `main` (T018 measured the first, fourth and fifth rows):

  | Path | Predicted today |
  |---|---|
  | `/%20` | 200, Hebrew home |
  | `/%20?x=1` | 404 he |
  | `/he/%20` | 307 to `/` (next-intl's default-locale redirect also goes through `new URL`) |
  | `/en/%20` | 200, English home |
  | `/en/%20?x=1` | 404 en |
  | `/sign-in%20` | 200, Hebrew sign-in page |
  | `/en/sign-in%20` | 200, English sign-in page |
  | `/he/sign-in%20` | 307 to `/sign-in` |

  The `sign-in` rows are the concrete aliasing: a real page served under a second URL.

**Repeated slashes: Next already redirects before the proxy (to be confirmed by curl).**
- `next/dist/server/lib/router-utils/resolve-routes.js` (about line 107), at the very top of
  `resolveRoutes` and before the middleware step: if the raw path (`req.url` before `?`) contains
  `//` or `\`, Next answers **308** with `normalizeRepeatedSlashes`. That function turns `\` into
  `/`, then `//+` into `/`. `base-server.js` (about line 579) does the same in `handleRequestImpl`.
  So `//en` should give 308 to `/en`, and `//evil.example` 308 to `/evil.example` (a path, not a
  protocol-relative URL). `router-server.js` writes `location` from `url.format(parsedUrl)`.
- The route list in `resolve-routes.js` (`calculateRoutes`) runs `fsChecker.redirects` before the
  `middleware` entry. The built-in trailing-slash redirect `/:path+/` → `/:path+`
  (`lib/load-custom-routes.js`, `trailingSlash: false`) is one of them. So `/en/a/` gives 308 to
  `/en/a` before the proxy runs. Both are skipped in Next's `minimalMode`, which we do not use.
- `decodeURI` never decodes `%2F` (`/` is reserved). It does decode `%5C` to `\`, but next-intl's
  `sanitizePathname` turns `\` back into `%5C`. So no encoded form makes a `//` inside next-intl. The one way to get one was tab/LF/CR between two slashes, and T018
  already sends those to the 404.
- So the planner expects **no code change for slashes**, only evidence. The T018 security review
  saw `/en//` and `/a//b` give 308 on `next dev`. This task measures the full list on both servers.

**Already equivalent and left alone (record only):**
- Percent-encoded unreserved characters (`/%65n/sign-in`) are the same URL under RFC 3986 §6.2.2.2.
  T018 Security #2 put the rule for them into T028: path checks use the decoded form.
- The locale prefix in another case (`/EN/sign-in`) gets next-intl's 307 to `/en/sign-in`.
- Dot segments (`/en/x/../sign-in`, `/en/%2e%2e/sign-in`) are resolved by the URL parser before the
  proxy sees `request.nextUrl`.

### Decisions (planner)
1. **A decoded path that ends in U+0020, optionally followed by slashes, is malformed.** It gets
   the same treatment as T018's control characters: `malformedPathRewrite` returns the rewrite to
   the locale-prefixed path with every `%` escaped as `%25`. Examples: `/en/%20` → `en`,
   `/en/%2520`; `/%20` → `he`, `/he/%2520`; `/he/%20` → `he`, `/he/%2520`. Exact condition: the
   `decodeURI` result matches `/ \/*$/` (in `isMalformed`, beside `\p{Cc}`).
   - The optional slashes are there because next-intl removes a trailing slash before it builds
     the target. Next's trailing-slash 308 catches it first today, but the rule should not depend
     on that.
   - Rejected: `/ $/` alone, which leaves `/en/a%20/` to Next's redirect; and `\s` or `.trim()`
     semantics, which would 404 NBSP and U+2028 although nothing strips them (they are not aliases).
   - Not included: a space anywhere else (start of a segment, middle, end of a segment that is
     not last). Nothing strips those, so the URL is distinct, and a space can be legitimate.
   - `/he/%20` changes from a 307 to `/` into a 404, like `/he/%00` in T018.
2. **404, not a redirect to the path without the space.** A redirect would make the proxy write
   a `location` from decoded input, which adds open-redirect surface. It would also differ from
   T018's rule for control characters. The board row says 404. See Open question 1.
3. **No code for repeated slashes, `%2F` or `%5C`, if curl confirms the source reading.** Next's
   308 runs before the proxy. A slash rule in the proxy would be dead code (Open question 2).
   **If a measurement contradicts this**, the builder stops and reports to the orchestrator
   instead of widening the rule. That means a `//` spelling that reaches the proxy, a `location`
   that starts with `//` or names another host, or an encoded-slash spelling that answers 200 or
   redirects to a page.
4. **No new function, no new strings.** `isMalformed` gets one more condition. The comments above
   `malformedPathRewrite`, the step-1 comment in `proxy.ts` and README step 1 say what
   "malformed" now covers, and that repeated slashes are Next's 308.

### In scope
- `isMalformed` / `malformedPathRewrite` in `apps/web/src/proxy-paths.ts`: the trailing-space
  condition and the comment.
- Unit tests in `apps/web/src/proxy-paths.test.ts` and `apps/web/src/proxy.test.ts`.
- The step-1 comment in `apps/web/src/proxy.ts` (comment only).
- `apps/web/README.md`, "Routing details worth knowing", step 1: trailing space, plus one sentence
  that repeated slashes and backslashes get Next's 308 before the proxy.
- Curl evidence (before and after, `next dev` and `next start`) and two screenshots under
  `tasks/evidence/T024/`.
- **Proposed, not edited** (outside this session's area), written word for word in the Outcome
  draft:
  - the `docs/references/web-i18n-rtl.md` Gotchas line;
  - a `HANDOFF.md` Known Issues addition: the proxy relies on Next's 308 for `//` and `\`, so
    re-measure on any Next upgrade.

### Out of scope
- Any change to `global-not-found.tsx`, `next.config.ts`, `[locale]/layout.tsx`, the matcher, the
  static-file step, the session refresh, or next-intl. Nothing in `apps/web/messages/*`, which is
  read only.
- Spaces that are not at the end of the path, and the non-ASCII whitespace that nothing strips
  (NBSP, U+2028, U+3000, BOM). The tests pin them as unchanged.
- Percent-encoded unreserved characters (`/%65n`), case of the locale prefix (`/EN`), dot
  segments. Record what they do; do not change it (Open question 3).
- `Cf` characters (T018 Open question 2) and 404 vs 400 (T018 Open question 3).
- The query string. Raw (unencoded) spaces or controls in the request line: Node answers 400
  before the proxy (T018 security review).
- A proxy-level rule for `//`, `%2F` or `%5C` (decision 3).

### Acceptance criteria
> **Amended 2026-11-29.** See "Amendment 1" under Owner approval: U+2028/U+2029 anywhere are
> malformed. AC 1–4 and AC 6 gain rows for them, and AC 3 loses its `%E2%80%A8` null row.

1. **Unit, trailing-space rewrites (fail on `main` today).** In `proxy-paths.test.ts`, a new
   `it.each` table. `malformedPathRewrite` returns these `{ locale, pathname }`:
   - `/%20` → `he`, `/he/%2520`
   - `/he/%20` → `he`, `/he/%2520`
   - `/en/%20` → `en`, `/en/%2520`
   - `/en/a%20` → `en`, `/en/a%2520`
   - `/sign-in%20` → `he`, `/he/sign-in%2520`
   - `/he/sign-in%20` → `he`, `/he/sign-in%2520`
   - `/en/sign-in%20` → `en`, `/en/sign-in%2520`
   - `/en/sign-in%20%20` → `en`, `/en/sign-in%2520%2520`
   - `/en/sign-in%20/` → `en`, `/en/sign-in%2520/`
   - `/%20/` → `he`, `/he/%2520/`
   - `/en%20` → `he`, `/he/en%2520` (the raw first segment is not a locale, as with `/en%ZZ`)
   - `/robots.txt%20` → `he`, `/he/robots.txt%2520`
   - `/en/x.png%20` → `en`, `/en/x.png%2520`

   The build log pastes the vitest summary line of this table failing on the unchanged code.
2. **Unit, the target survives the URL parser and is not malformed itself.** For every row of
   the new table, `new URL(result.pathname, "http://127.0.0.1:3000")` has host `127.0.0.1:3000`,
   and its `pathname` equals `result.pathname` exactly. Also, for every row of the new table **and
   of the existing `%ZZ` and control-character tables**, `malformedPathRewrite(result.pathname)`
   is `null`. That makes a second proxy run on the target a no-op for step 1 (HANDOFF: the proxy
   may run twice).
3. **Unit, unchanged paths.** `malformedPathRewrite` returns `null` for:
   - `/`, `/en`, `/en/`
   - `/a%20b`, `/%20en`, `/en/%20sign-in`, `/en/sign-in%20/x` (a space that is not at the end)
   - `/en/sign-in%C2%A0`, `/en/sign-in%E2%80%A8`, `/en/sign-in%E3%80%80`, `/en/sign-in%EF%BB%BF`
     (whitespace that is not stripped)
   - `/en/sign-in%2520` (the text `%20`)
   - `/en/%2Fsign-in`, `/en%2Fsign-in`, `/en/sign-in%2F`, `/en/sign-in%5C`
   - `/%D7%90%20%D7%91` (Hebrew with an inner space)

   The existing `/%20` row moves from the null list to the AC 1 table; it is the only existing
   test case that changes. Every other existing case passes unchanged.
4. **Unit, proxy function (fail on `main` today).** In `proxy.test.ts`:
   - `/%20` gives an `x-middleware-rewrite` ending in `/he/%2520`,
     `x-middleware-request-x-next-intl-locale: he`, and next-intl is not called.
   - `/en/sign-in%20` gives `/en/sign-in%2520`, locale `en`, and next-intl is not called.
   - `/he/%20` gives a rewrite ending in `/he/%2520` and no `location` header (it is no longer a
     redirect).
   - In "session refresh in the proxy", the "does not touch Auth" list gains `/%20` and
     `/en/sign-in%20`.
5. **Before, on `main`, `next start`.** The build log records status, `<html>` tag, h1 and
   `location` for every path in AC 6–9, run on the unchanged code before the fix. That confirms or
   corrects the planner's predictions. Mark each prediction "confirmed" or "corrected"; a
   correction to a slash or encoded-slash row triggers decision 3's stop.
6. **After, trailing-space spellings, on `next dev` and `next start`.** Each gives status 404, no
   `location`, a `__next_error__` count of 0, and the not-found h1:
   - **Hebrew** (`<html lang="he" dir="rtl">`, h1 `הדף לא נמצא`), unprefixed and `/he/`: `/%20`,
     `/%20?x=1`, `/he/%20`, `/he/%20?x=1`, `/sign-in%20`, `/he/sign-in%20`, `/sign-in%20?x=1`,
     `/robots.txt%20`.
   - **English** (`<html lang="en" dir="ltr">`, h1 `Page not found`): `/en/%20`, `/en/%20?x=1`,
     `/en/sign-in%20`, `/en/sign-in%20%20`, `/en/sign-in%20?x=1`, `/en/x.png%20`.
   - **With a trailing slash**: `/en/sign-in%20/` and `/sign-in%20/` give a 308 whose `location`
     path is `/en/sign-in%20` and `/sign-in%20`. That target then gives the 404 above (English and
     Hebrew).
7. **After, repeated slashes and backslash, on both servers (no code change).** Each first
   response is a 308.
   - Its `location` is a path that starts with exactly one `/` and contains no `//`. If the
     location is absolute, its host is the request's own host.
   - Following redirects (`curl -sL --max-redirs 5 --path-as-is`) ends at the canonical page or at
     the localized 404, never at a page served under the slashed URL.
   - Expected final stops:

     | Path | Final URL and answer |
     |---|---|
     | `//en` | `/en`, 200 English home |
     | `/en//sign-in` | `/en/sign-in`, 200 English sign-in |
     | `/en/sign-in//` | `/en/sign-in` (via `/en/sign-in/`), 200 |
     | `/en//` | `/en`, 200 |
     | `//` | `/`, 200 Hebrew home |
     | `///` | `/`, 200 Hebrew home |
     | `//sign-in` | `/sign-in`, 200 Hebrew sign-in |
     | `/he//sign-in` | `/sign-in` (via next-intl's 307), 200 Hebrew sign-in |
     | `//evil.example` | `/evil.example`, 404 Hebrew; `evil.example` never appears as a host in any `location` |
     | `//%20` | `/%20`, 404 Hebrew |
     | `/en//%20` | `/en/%20`, 404 English |

   - A raw backslash, `/\evil.example`: record what happens (Node's 400, or a 308 to
     `/evil.example`). It must not redirect to another host.
   - Any other result triggers decision 3's stop.
8. **After, encoded slash and backslash, on both servers.** These give the localized 404, with no
   `location`, and are not rewritten by the proxy:
   - English: `/en/%2Fsign-in`, `/en/sign-in%2F`, `/en/sign-in%5C`
   - Hebrew: `/en%2Fsign-in`, `/%5C%5Cevil.example`

   A 200 or a redirect on any of them triggers decision 3's stop.
9. **After, unchanged behaviour, on both servers.**
   - `/` 200 Hebrew; `/en` 200 English; `/he` 307 to `/`.
   - `/sign-in` 200 Hebrew; `/en/sign-in` 200 English.
   - T018's control-character list and `/%ZZ`, `/en/%ZZ` still give 404 in the right language.
   - The AC 3 "space not at the end" and "not stripped" spellings that are routes-to-nothing
     (`/en/sign-in%20/x`, `/en/%20sign-in`, `/en/sign-in%C2%A0`, `/a%20b`) still give 404, as
     recorded in AC 5.
   - `/%65n/sign-in`, `/EN/sign-in` and `/en/x/../sign-in` give what AC 5 recorded (out of scope,
     not changed).
10. **Screens.** Two screenshots in `tasks/evidence/T024/`, looking the same as T018's
    control-character pages: `/sign-in%20` (Hebrew, RTL) at 390 px and `/en/sign-in%20` (English,
    LTR) at 1280 px. Use T018's 390 px method (CDP `Emulation.setDeviceMetricsOverride`); record
    `innerWidth` and `scrollWidth` for the 390 px one.
11. **No new strings.** `git diff main -- apps/web/messages` is empty.
12. **Docs match the code.**
    - README step 1 names the trailing space beside control characters and says repeated slashes
      and backslashes get Next's 308 before the proxy.
    - The `proxy.ts` step-1 comment and the `proxy-paths.ts` comment say the same.
    - The Gotchas line and the HANDOFF Known Issues line are written out word for word in the
      Outcome draft.
13. `make verify` passes; paste the output (SKIP stages are listed as skips, not passes). A pull
    request is open with the `verify` check green.

### Files likely touched
- `apps/web/src/proxy-paths.ts`
- `apps/web/src/proxy-paths.test.ts`
- `apps/web/src/proxy.test.ts`
- `apps/web/src/proxy.ts` (comment only)
- `apps/web/README.md`
- `tasks/T024-one-url-one-page.md` (Build log, Outcome draft), `tasks/evidence/T024/` (new)

Estimated change: about 120–150 lines, excluding the evidence files. That is about 15 in
`proxy-paths.ts`, about 70–90 in the two test files, and about 20 of comments and README.

### Test plan
- **Unit (vitest, `apps/web`):** AC 1–4 as `it.each` tables beside the existing ones. Write them
  first, run them on the unchanged code, and paste the failures. Then make the fix.
- **No integration, tenant, contract, replay or eval layer:** there is no API, data or model
  change, and no real Claude API call.
- **No e2e yet (T013):** the curl checks in AC 5–9 and the screenshots in AC 10 stand in, on both
  `next dev` and `next start`.
  - Build for `next start` with `pnpm --filter @aibos/web build`.
  - Always send paths with `curl --path-as-is`, so curl does not squash `//` or dot segments.
  - Use `-w '%{http_code}'` for status and `-D -` for `location`.
  - Reuse T018's line format: `path | status | <html> | h1 | loc | next_error`. See
    `tasks/evidence/T018/curl-after-start.txt`.
- Propose (Outcome draft) that T013's Playwright suite include `/en//sign-in` → `/en/sign-in` and
  `/en/sign-in%20` → 404. That would catch a Next upgrade that drops the 308.

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel"). `reviewer` always;
each specialist with one line of reason.

- `reviewer`: checks that the brief is met, the one-condition change stays simple, the scope
  holds (no slash rule, no NBSP, no strings), and the docs match the code.
- `ux-reviewer` (required by `ui`): checks the 404 page for the new spellings in Hebrew RTL and
  English LTR at both widths, that there are no new strings, and that well-formed pages
  (`/sign-in`, `/en/sign-in`) are unchanged.
- `security-reviewer` (recommended; the table requires it for "a public endpoint"): the diff
  changes request-path handling at the public request edge, as in T018.
  - The bug is a normalization differential: `/en/sign-in%20` is served as `/en/sign-in`.
  - AC 7 rests on Next's 308 for `//evil.example`-style paths, a protocol-relative open-redirect
    surface. The security reviewer should confirm that no `location` names another host and that
    the rewrite target stays on the origin.
  - The task is not tagged `security`, so no owner approval follows.
- Not proposed: `qa-reviewer` (no `schema`/`security`/`ai` tag, no new test layer or stage).

### Risks and invariants at stake
- **Over-matching.** A broader class (`\s`, `.trim()`, any space) would 404 distinct, legitimate
  URLs. AC 3 pins the spaces and whitespace that must stay untouched, with Hebrew included.
- **Same-origin rewrite (T015).** The target must keep starting with `/he/` or `/en/` (AC 2; the
  existing `//evil.example/%ZZ` cases keep passing).
- **Safe to run twice (HANDOFF Known Issues).** The change is a pure function of the path. The
  rewrite target is never malformed itself (AC 2), so a second run does not stack escapes.
  `/robots.txt%20` is a one-segment static-looking path; AC 6 checks it end to end.
- **Reliance on Next 16.4.6 internals.** The slash case depends on Next's 308 running before the
  proxy (`resolve-routes.js`, `base-server.js`). An upgrade could change it. The HANDOFF line and
  the proposed T013 e2e case make that visible.
- **Behaviour change.** `/he/%20` and `/he/sign-in%20` go from a 307 redirect to a 404. That is
  intended and matches `/he/%00`.
- **Hebrew RTL default, no hard-coded strings** (overview §6, invariant 14): the existing page and
  catalogues are reused and nothing is written.

### Read first
- `tasks/T018-web-followups.md`: the whole file, especially Decisions, the Security review (#1,
  #2, "Repeated slashes"), Code note 4 and the Build log (screenshot method, curl format).
- `tasks/T015-web-edge-cases.md`: Decisions and the Security review (the same-origin rewrite, the
  proxy running twice).
- `apps/web/src/proxy.ts`, `apps/web/src/proxy-paths.ts`, both test files, and
  `apps/web/src/app/global-not-found.tsx` (read only).
- `apps/web/README.md`, "Routing details worth knowing".
- `docs/references/web-i18n-rtl.md`, Gotchas (the T018 line about `sanitizePathname` and the URL
  parser).
- Installed sources, if you need to re-check a claim:
  - `node_modules/next-intl/dist/esm/development/middleware/{middleware,utils}.js`
  - `node_modules/next/dist/server/lib/router-utils/resolve-routes.js` (top of `resolveRoutes`,
    `calculateRoutes`)
  - `node_modules/next/dist/shared/lib/utils.js` (`normalizeRepeatedSlashes`)
  - `node_modules/next/dist/lib/load-custom-routes.js` (trailing-slash redirect)
- `.claude/rules/web.md`, `docs/process/testing.md`, `docs/process/definition_of_done.md`
  (`ui` lines).

### How this session runs (batch rules)
This task runs as one session under an orchestrator (`docs/process/workflow.md`, "One
orchestrator, several task sessions").
- Stop at an open pull request with green CI. Do not merge, and do not merge `main` into the
  branch.
- Do not edit `tasks/BOARD.md` or `HANDOFF.md`. Proposed rows and lines go in the Outcome draft.
- Never run `make down`, restart the stack, or run `supabase db reset`. This worktree has no
  `node_modules`, so run `make setup` first. `make up` is idempotent and writes this worktree's
  `.env`. If the stack is not already running, ask the orchestrator instead of starting it.
- Dev server on port **3324**. For `next start` use **3325**; check with `lsof -i :3325` that it
  is free first. Stop servers by PID only, never with `pkill`.
- No real Claude API calls.
- File area: `apps/web/**` except `apps/web/messages/*` (read only), plus this task file and
  `tasks/evidence/T024/`. Not: `apps/api`, `apps/workers`, `Makefile`, `scripts/`, root
  `package.json` / `pnpm-lock.yaml` (no new dependency), `supabase/`, `tests/` outside
  `apps/web`, `docs/`.
- Node 24: `source ~/.nvm/nvm.sh && nvm use 24` before pnpm or a commit.

### Open questions
Work can start; none of these blocks the task.
1. **404 or a redirect to the path without the space?** A link pasted with a trailing `%20`
   (`/sign-in%20`) would be friendlier as a redirect to `/sign-in`. **Recommendation: 404**, as
   the board row says. It matches T018's rule for control characters. It keeps the proxy from
   writing a `location` built from decoded input. Browsers usually trim a pasted address anyway.
   The owner can ask for a redirect later; that would be a new row.
2. **A proxy-level `//` guard, as defence in depth?** **Recommendation: no.** Next's 308 runs
   before the proxy in both request paths (`resolve-routes.js` and `base-server.js`), so the rule
   would be dead code that no curl could exercise. Instead, record the reliance in HANDOFF Known
   Issues next to the existing Next 16.4.6 workarounds, and add the e2e case to T013. If AC 5 or
   AC 7 shows a `//` spelling reaching the proxy, decision 3's stop applies and the orchestrator
   decides.
3. **RFC-equivalent spellings (`/%65n/sign-in`, `/EN/sign-in`, dot segments).**
   **Recommendation: leave them.** They are the same URL under RFC 3986 §6.2.2 or WHATWG parsing.
   `/EN` already redirects, and dot segments are resolved before the proxy sees `nextUrl`. The
   encoded-letter differential is covered by T028's rule that path checks use next-intl's decoded
   form. No new row.
4. **Wording.** No new or changed text is needed in `apps/web/messages/{he,en}.json`. The
   existing `NotFound.*` messages fit "this address does not exist". No question for the owner.

### Owner approval
Needed? (yes for `schema`, `security`, `paid`, `owner`, or a scope change) · Given on:
2026-11-28 — owner's standing approval, typed in the orchestrator session; brief approved by the
orchestrator. Decisions it sent:
- **Panel:** `reviewer` + `ux-reviewer` + `security-reviewer` (confirmed: the change is path
  handling at the public edge).
- **Q1:** 404, not a redirect. The board row says so, it matches T018, and it never builds a
  `location` from decoded input; it is also the more secure option.
- **Q2:** No `//` code guard: it would be dead code behind Next's 308. In exchange, AC 7's curl
  table is required evidence. The Outcome draft carries the HANDOFF Known Issues line "relies on
  Next 16.4.6's 308 for `//` and `\`; recheck on any Next upgrade" next to the existing
  globalNotFound/skipProxyUrlNormalize line, and proposes the two T013 Playwright cases. If curl
  shows any `//` or `\` spelling reaching another host, or serving a page without the 308, STOP
  and report to the orchestrator.
- **Q3:** Leave them; no new row.
- **Q4:** No wording change. AC 11 (`git diff main -- apps/web/messages` is empty) is a hard
  criterion.
- The behaviour change `/he/%20` (307 → 404) is accepted.
- Ports 3324 (dev) / 3325 (`next start`) are fine. Stop every dev or `next start` server before
  reporting.

**Amendment 1:** 2026-11-29 — orchestrator decision under the owner's standing approval: widen to
U+2028/U+2029 anywhere (measured truncation in next-intl 4.16.2 getNormalizedPathname).
- **Measured:** the before run on `main` under `next start` is in
  `tasks/evidence/T024/curl-before-start.txt`.
  - `/en/sign-in%E2%80%A8` and `/en/sign-in%E2%80%A9` are 200 English sign-in.
  - `/en/%E2%80%A8sign-in` and `/en/%E2%80%A8` are 200 English home.
  - `/he/sign-in%E2%80%A8` is 307 to `/sign-in`.
  - `/en/sign%E2%80%A8-in` is 404.
- **Cause:** next-intl's `getNormalizedPathname` (`dist/.../middleware/utils.js:64`) matches
  `^(prefixes)/(.*)` with the `i` flag only. `.` does not match the line terminators U+2028 and
  U+2029, so everything from the first one onward is dropped.
- **Rule:** a decoded path that contains U+2028 or U+2029 **anywhere** is malformed. It gets the
  same localized 404 rewrite as `\p{Cc}`. Write the regex with escapes (`  ` or
  `\p{Zl}\p{Zp}`), never literal characters. The comments above `malformedPathRewrite`, in
  `proxy.ts` step 1 and README step 1 say why: next-intl's `(.*)` stops at line terminators.
- **AC changes:**
  - **AC 3:** drop the `/en/sign-in%E2%80%A8` null row. NBSP, U+3000 and BOM stay null.
  - **AC 1 and AC 4:** add U+2028 and U+2029 rows, at least these: trailing (`/en/sign-in%E2%80%A8`,
    `/en/sign-in%E2%80%A9`), leading (`/en/%E2%80%A8sign-in`), mid-segment (`/en/sign%E2%80%A8-in`),
    `/he/`-prefixed (`/he/sign-in%E2%80%A8`) and unprefixed (`/sign-in%E2%80%A8`, `/%E2%80%A8`).
  - **AC 2:** covers the new targets.
  - **AC 6:** after-fix curl covers the same spellings on dev and start, in both locales, with
    and without `?x=1`. Each gives 404 with the right `lang`/`dir`.
- **Dot segments** (`/en/%2e%2e/sign-in` is 200 **Hebrew** sign-in; `/en/x/../sign-in` is 200
  English) stay out of scope. They go in the Outcome draft as a proposed follow-up row, with the
  curl evidence. The orchestrator numbers it.

---

## Build log — written by `builder`

### What was built
- `apps/web/src/proxy-paths.ts`: `isMalformed` decodes once and also returns true for U+2028/U+2029
  anywhere (`/[\u2028\u2029]/`, written with escapes) and for a decoded path that ends in a space,
  with or without slashes after it (`/ \/*$/`). Same `malformedPathRewrite`, so the same localized
  404 rewrite with every `%` escaped. The comment now lists the four kinds and says repeated slashes
  are Next's 308.
- `apps/web/src/proxy.ts`: step-1 comment only.
- `apps/web/README.md`: step 1 names the trailing space and U+2028/U+2029 with the cause for each,
  and says repeated slashes and backslashes get Next's 308 before the proxy.
- `apps/web/src/proxy-paths.test.ts`: trailing-space table (AC 1, 13 rows), line-terminator table
  (amendment, 12 rows: trailing, leading, mid-segment, U+2029, doubled, `/he/`, unprefixed), URL-parser
  survival for both tables, "the rewrite target is not malformed" for both new tables plus the
  existing `%ZZ` and control tables (AC 2), AC 3 null rows (`/en/` added; no U+2028 row; `/%20` moved
  out). The `%ZZ` table became a named const so AC 2 can reuse it.
- `apps/web/src/proxy.test.ts`: AC 4 (`/%20`, `/en/sign-in%20`, `/he/%20` with no `location`), four
  line-terminator paths, and `/%20`, `/en/sign-in%20`, `/en/sign-in%E2%80%A8` added to "does not touch
  Auth".
- `tasks/evidence/T024/`: `unit-before-fix.txt`, `unit-after-fix.txt`, `curl-before-start.txt`,
  `curl-after-start.txt`, `curl-after-dev.txt`, `he-sign-in-trailing-space-390.png`,
  `en-sign-in-trailing-space-1280.png`, `make-verify.txt`.
- Commits: `688f2e0` (failing tests, before evidence), `474896d` (fix, comments, README); the
  evidence from the after runs and this log are in the commit that follows.
- No change to `messages/`, `next.config.ts`, the matcher, `global-not-found.tsx`.

### Decisions and deviations from the brief
- Amendment 1 (U+2028/U+2029) applied as written. The first before run found the contradiction and
  the build stopped; the orchestrator widened the rule.
- Test failing before the fix: `Test Files  2 failed (2)` / `Tests  85 failed | 133 passed (218)`
  (75 in `proxy-paths.test.ts`, 10 in `proxy.test.ts`). After: `Test Files  2 passed (2)` /
  `Tests  218 passed (218)`; whole web suite `24 passed`, `493 passed`.
- AC 5 (before, `next start`, unchanged code): every prediction in the planner's table is
  **confirmed** (`/%20` 200 he home; `/%20?x=1` 404; `/he/%20` 307 to `/`; `/en/%20` 200;
  `/sign-in%20` 200 he; `/en/sign-in%20` 200; `/he/sign-in%20` 307 to `/sign-in`). Extra rows:
  `/he/%20?x=1` is 307 to `/%20?x=1`; `/en/sign-in%20%20` is 200. **Corrected:** U+2028 is not
  harmless (see amendment); NBSP, U+3000, BOM, U+0085 and U+200B are 404, so they are not aliases.
  Slash and encoded-slash rows: all confirmed, no stop. `evil.example` is never a host in a
  `location`; raw `/\evil.example` gives 308 to `/evil.example` (404 he at the end).
- AC 6 after, both servers: every listed trailing-space spelling is 404 with the right `lang`/`dir`,
  no `location`, `__next_error__` 0; `/en/sign-in%20/` and `/sign-in%20/` are 308 to
  `/en/sign-in%20` and `/sign-in%20`, which give 404 (`curl-after-*.txt`). The U+2028/U+2029 rows,
  with and without `?x=1`, `/he/`, unprefixed and English, are all 404 with the right language.
- AC 7 after: all first responses 308 with a one-slash path location; final stops are exactly the
  brief's table (`//%20` and `/en//%20` now end at 404). AC 8: all five encoded spellings 404, no
  `location`. AC 9: unchanged, including T018's list. The dev and start outputs differ only in the
  header name case (`Location` vs `location`).
- `/en/sign-in%E2%80%A8` also sits in the "unchanged" section of the curl files (an old label:
  "space not at the end / not stripped"); it is now 404, which is intended.
- AC 10: screenshots taken with headless Chrome and CDP `Emulation.setDeviceMetricsOverride`
  against `next start` (script not in the repo). `/sign-in%20` at 390 px: `lang` he, `dir` rtl,
  h1 `הדף לא נמצא`, `innerWidth` 390, `scrollWidth` 390. `/en/sign-in%20` at 1280 px: lang en, dir
  ltr, h1 `Page not found`. I viewed both: same layout as T018's control-character pages.
- AC 11: `git diff main --stat -- apps/web/messages` is empty.
- My first screenshot attempt left a headless Chrome running (profile in the scratchpad); I killed
  those processes by PID. Both servers (3324, 3325) are stopped.
- No literal U+2028/U+2029 in any source file (checked with `grep -P`).

### `make verify` output
Stages: doctor, lint, typecheck, imports, test (643 passed Python; web 24 files / 493 tests),
secrets, integration (405 passed, 1 skipped), contract-check, build. Two stages print SKIP and are
not passes: `SKIP tenant isolation - not implemented yet, delivered by T009` and
`SKIP LLM replay - not implemented yet, delivered by T104`. Full output:
`tasks/evidence/T024/make-verify.txt`.

```
RESULT: pass
```

### Not done / open questions
- No pull request opened and nothing pushed (orchestrator's job). The review panel has not run.
- **Proposed, not edited (outside my area):**
  - `docs/references/web-i18n-rtl.md` Gotchas line: "next-intl 4.16.2 gives one page for several
    spellings: its `new URL(...)` strips a trailing space (`/en/sign-in%20` is served as
    `/en/sign-in`), and its `getNormalizedPathname` matches the path with `(.*)`, which stops at
    U+2028 and U+2029 (`/en/sign-in%E2%80%A8` is served as `/en/sign-in`, `/en/%E2%80%A8sign-in` as
    `/en`). The proxy sends these paths to the 404 (T024). Other whitespace (NBSP, U+3000, BOM) is
    kept and is a distinct URL."
  - `HANDOFF.md` Known Issues, next to the globalNotFound/skipProxyUrlNormalize line: "The proxy
    relies on Next 16.4.6's 308 for `//` and `\` (it runs before the proxy, in `resolve-routes.js`
    and `base-server.js`); recheck with `curl --path-as-is` on any Next upgrade (T024 evidence)."
  - T013 Playwright cases: `/en//sign-in` redirects to `/en/sign-in`; `/en/sign-in%20` is the 404
    (`lang` en); `/en/sign-in%E2%80%A8` is the 404.
- **Proposed follow-up row (dot segments).** `/en/%2e%2e/sign-in`, `/he/%2e%2e/sign-in` and
  `/%2e%2e/sign-in` all give 200 **Hebrew** sign-in (no redirect), while `/en/x/../sign-in` gives
  200 **English** sign-in. So one page is served under several spellings, and the same-language
  rule differs: the raw `/en/%2e%2e/...` path is not treated as an `/en` URL. Evidence: the last
  rows of `curl-after-start.txt` and `curl-after-dev.txt`, section "out of scope equivalents" (the
  `/en/%2e%2e/` and `/en/x/../` rows are the same on unchanged code in `curl-before-start.txt`). Suggested fix: a redirect or the 404
  for a decoded path that has a `.`/`..` segment, decided with the owner; it touches the proxy
  and T028's "path checks use the decoded form" rule. Not changed here (Amendment 1 keeps it out
  of scope). Also recorded unchanged: `/%65n/sign-in` is 200 English (same URL under RFC 3986).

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
