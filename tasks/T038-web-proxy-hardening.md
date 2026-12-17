# T038 — Web proxy hardening: no framing, one language for odd spellings, a safe language switch

| | |
|---|---|
| Phase | Before the pilot (`tasks/BEFORE_PILOT.md`, merged T038 + T054 + T031 N1), taken now by the owner's choice |
| Track | `full` |
| Tags | `security` `ui` |
| Depends on | T024, T028, T031 (all merged) |
| Branch | `task/T038-web-proxy-hardening` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
No web page can be framed by another site (sign-in first), odd URL spellings get the 404 in next-intl's language, and the
language switch never carries a hostile `?next=`: the T024/T028/T031 notes, closed before real owners sign in (pilot).

### In scope
- **Framing.** `Content-Security-Policy: frame-ancestors 'none'` and `X-Frame-Options: DENY` on every response, set once
  in `apps/web/next.config.ts` `headers()` (`source: "/:path*"`). Why there and not in `proxy.ts` (source reading, Next
  16.4.6 under `apps/web/node_modules/next/dist/`): `server/lib/router-utils/resolve-routes.js` puts the header routes
  before redirects and the proxy (`calculateRoutes`, l.49-62), collects their values in `resHeaders` (l.545-566), returns
  them with the proxy's rewrite, `next` and redirect (l.442-525); `server/lib/router-server.js` l.447-451 sets them on
  every response (redirect, `public/` file, `/_next/` asset, render, 404). The proxy (rejected) misses `/_next/`, `/api/`
  and Next's 308s, and has four exits to remember. next-intl's plugin keeps `headers` (`plugin.cjs`, `getNextConfig`).
  Accepted gap: Next's repeated-slash 308 (`/en//sign-in`) returns before any header route (`resolve-routes.js`
  l.106-113); its target carries the headers.
- **404 language from the decoded path.** The language the proxy picks for its own 404s (malformed rewrite, static-file
  early return) follows next-intl: the first segment decoded with `decodeURI` and compared case-insensitively
  (`next-intl/dist/esm/development/middleware/middleware.js` l.15, `utils.js` l.97-103 and l.197). So `/%65n/sign-in%20`,
  `/EN/sign-in%20`, `/En/%ZZ`, `/EN/x.json` give the English 404. T028's "path checks use the decoded form".
- **Dot segments: pin and document, no code path** (pending owner Q1). `request.nextUrl` is built with the WHATWG parser
  (`server/web/adapter.js` l.114 `new NextURL`, `server/web/next-url.js` `parseURL`), which resolves `.`, `..`, `%2e`,
  `.%2E`, `%2e%2e` before the proxy runs; Next's routing does the same (`shared/lib/router/utils/parse-relative-url.js`),
  and `server/next-server.js` `runMiddleware` (l.1157-1164) hands the proxy no raw path. So `/en/%2e%2e/sign-in` is
  `/sign-in` (Hebrew is right: `..` removes `en`); `/en/x/../sign-in` is `/en/sign-in`: not a differential (T024).
- **Language switch.** `switchHref` (`src/i18n/switch-href.ts`, used by `src/components/locale-switch.tsx`) keeps a `next`
  only when there is exactly one and `safeNextPath(value) === value` (`src/auth/next-path.ts`); otherwise every `next` is
  dropped (the page then uses its default). Every other parameter is kept, in order.
- README "Routing details", the `proxy.ts` header comment, and `docs/references/web-i18n-rtl.md` (Gotchas) say the above.

### Out of scope
- T086; any other CSP directive or header; API/worker/database; a redirect or 404 for dot segments or `/%65n/` (Q1);
  the raw-path callback branches (safe direction); no new strings, components or screens. `Makefile`, `scripts/`, root
  files, `gotchas.md`, `BOARD.md`, `HANDOFF.md`, `BEFORE_PILOT.md`: proposed lines go in the Outcome draft.

### Acceptance criteria
1. `src/next-config.test.ts`: `await config.headers()` is one rule, `/:path*`, exactly `frame-ancestors 'none'` and `DENY`.
2. On `next start` (`curl -s --path-as-is -D -`), each header appears exactly once on: `/sign-in` (next-intl rewrite),
   `/en/sign-in` (`next`), `/he/sign-in` (307), `/en/sign-in%20` (malformed rewrite, 404), `/robots.txt` and `/en/x.json`
   (static early return), `/auth/recovery` (callback branch), `/en/sign-in/` (Next's trailing-slash 308), `/nothing`
   (404), `/api/x` and a real `/_next/static/...` file (outside the proxy). `/en//sign-in` is recorded with neither.
3. `tests/e2e/urls.spec.ts` (`request.get`, `maxRedirects: 0`) asserts both headers on `/sign-in`, `/en/sign-in`,
   `/he/sign-in`, `/en/sign-in%20` and `/en/x.json`; and in Chromium a page on another origin (served by `page.route`)
   that frames `/sign-in` and `/en/sign-in` shows no sign-in heading inside the frame. Existing e2e stay green.
4. `proxy-paths.test.ts`: the malformed rewrite's locale is `en` for `/%65n/sign-in%20`, `/EN/sign-in%20`, `/En/%ZZ`,
   `/%65N/%00`, `/EN/%E2%80%A8`; `he` for `/%ZZ/sign-in%20`, `/en%2Fsign-in`, `/eng/sign-in%20`, `/%2565n/sign-in%20`,
   `/sign-in%20`. Targets start with `/<locale>/`, escape every `%`, give `null` again; T018/T024 rows unchanged.
5. `proxy.test.ts`: the static-file branch sets `x-next-intl-locale: en` for `/EN/x.json` and `/%65n/x.json`, `he` for
   `/x.json`; `localeFromPathname` (used by `global-error`) is unchanged.
6. `proxy.test.ts`: for `/en/%2e%2e/sign-in`, `/he/%2e%2e/sign-in`, `/%2e%2e/sign-in`, `/en/.%2E/sign-in`,
   `/en/x/../sign-in`, `/en/x/%2e%2e/sign-in`, `/en/%2e/sign-in`, the `NextRequest` next-intl receives has the resolved
   `nextUrl.pathname` (`/sign-in` ×4, `/en/sign-in` ×3), with no `.`/`..` segment after `decodeURI`.
7. Curl on `next start`: `/%65n/sign-in%20`, `/EN/sign-in%20`, `/En/%ZZ` are 404 `lang="en" dir="ltr"` "Page not found";
   `/%65n/sign-in` 200 English; `/EN/sign-in` 307 to `/en/sign-in`; the three `%2e%2e` spellings 200 Hebrew sign-in;
   T024's `curl-after-start.txt` list re-run gives the same status and language on every other row.
8. `switch-href.test.ts`: kept: `next=%2Faccount`, `next=%2Fbusinesses%2Fx`; dropped: `%2F%2Fevil.example`,
   `https%3A%2F%2Fevil.example`, `%2F.%2F%2Fevil.example`, `%2F%5Cevil`, empty `next=`, two `next` values;
   `error=link&next=%2F%2Fevil.example` → `?error=link`; the existing rows (no `next`) are byte-identical.
9. In a real browser (e2e or the verifier): on `/sign-in?next=//evil.example` and `/sign-up?next=//evil.example` the
   switch's `href` is `/en/sign-in` / `/en/sign-up`; with `next=/businesses` it keeps it. Both directions, Hebrew first.
10. `make verify` stages that need no stack (lint, typecheck, test, build) pass locally; CI `verify` and `e2e` green.

### Files likely touched
- `apps/web/next.config.ts`, `apps/web/src/next-config.test.ts`
- `apps/web/src/proxy.ts`, `apps/web/src/proxy-paths.ts`, `apps/web/src/proxy.test.ts`, `apps/web/src/proxy-paths.test.ts`
- `apps/web/src/i18n/switch-href.ts`, `.../switch-href.test.ts`, `apps/web/src/components/locale-switch.tsx` (comment)
- `tests/e2e/urls.spec.ts`, `apps/web/README.md`, `docs/references/web-i18n-rtl.md`, `tasks/evidence/T038/`

### Tests
- Unit (vitest): AC 1, 4, 5, 6, 8; bug-first, AC 4/5/8 fail on `main` (save it). Order: framing, 404 locale, switch, docs.
- E2E (Playwright, CI `e2e` leg): AC 3, 9. Do not send dot segments with `request.get` (its URL parser may resolve them).
- Evidence (no Docker here: no `make up`, `make e2e`, full `make verify`): `pnpm --filter @aibos/web build`, then
  `next start -H 127.0.0.1 -p <free port>` alone, `curl --path-as-is` into `tasks/evidence/T038/curl-*.txt` (AC 2, 7, before
  and after), and a scratch Playwright script for the frame and the switch (AC 3, 9) with screenshots; stop servers by PID.

### Review panel
`reviewer` (always) · `security-reviewer` (`security`: edge headers, path handling, the `next` redirect) ·
`qa-reviewer` (`security`: each AC tested at the right layer; the frame check fails without the headers) ·
`ux-reviewer` (full-track `ui`: the 404's language and the switch on sign-in/sign-up, Hebrew RTL and English).

### Risks, invariants and what to read first
- `frame-ancestors 'none'` forbids every embed (no `<iframe>` in `apps/web/src`, none in the product plan); a future
  embeddable page needs its own rule. T024 rules hold: rewrite targets start with `/he/` or `/en/` on the same origin
  and are safe to run twice. Hebrew stays the default (invariant 14). The switch keeps other queries (`keepDraft`).
- Read: T024 (Decisions, Security review), T028 Security #9, T031 N1, `apps/web/README.md` "Routing details",
  `docs/process/gotchas.md` l.133-137, `docs/references/web-i18n-rtl.md`, `playwright.md`, `docs/design/README.md`
  ("Sign-in frame"; no screen is drawn for sign-in, sign-up or the 404; only link targets and the 404's language change).

### Questions for the owner
- **Q1 (dot segments and `/%65n/`).** Options: A keep the RFC-correct page, pin it with tests and docs (no redirect, no
  404); B redirect to the canonical spelling; C the localized 404. **Recommendation: A.** Browsers resolve dot segments
  before sending, the page served is the right one, and the proxy never sees the raw path (B and C need Next internals or
  a hosting-proxy rule, out of this task). Work starts around it; if B or C, AC 6-7 are re-planned.
- **Q2 (switch).** Drop an unsafe `next` (recommended) rather than replace it with `/businesses`: same landing, cleaner link.

### Owner approval
Needed? yes (`security`) · Given on: 2026-12-17 (relayed by the orchestrator: approved as written; Q1 A; Q2 drop an unsafe `next`; AC5 stays)

---

## Build log — written by `builder`

Built on `task/T038-web-proxy-hardening` (Node 24 from `/opt/node24`; no Docker, so no `make e2e`/`make verify`/`make up`).
- **AC1** `next.config.ts` `headers()`: one rule `/:path*` with `frame-ancestors 'none'` and `DENY`; `next-config.test.ts` pins it.
- **AC4/5** `localeFromRawPath` in `proxy-paths.ts` (first segment, `decodeURI`, case-insensitive; only that segment is
  decoded so `/En/%ZZ` is English). Used by `malformedPathRewrite` and the static-file branch of `proxy.ts`; `localeFromPathname` unchanged.
- **AC6** Dot-segment rows pass on unchanged code (pinned, no code path, Q1 A). **AC8** `switchHref` drops an unsafe or repeated `next` (Q2).
- **AC2/7/3/9** curl on `next start` (before = main 6ceab22, after = branch) in `tasks/evidence/T038/curl-*.txt`; scratch Playwright frame/switch
  screenshots and hrefs there too. T024's list re-run: 75 rows, 0 differences (`curl-t024-rerun-after.txt`).
- Docs: README "Routing details", `proxy.ts` comment, `web-i18n-rtl.md` Gotchas, `locale-switch.tsx` comment.
Deviations and findings:
- AC2 said `/en/sign-in/` (trailing-slash 308) carries both headers: measured, it does NOT (internal priority redirect returns before the
  header routes, like `/en//sign-in`). No body, target has both. Documented as a second accepted gap; the e2e does not assert it.
- AC3 frame test: `page.route`-served pages cannot frame a loopback page at all (`ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS`, headers or not), so the
  test would pass without the headers. The spec serves the framing page from a `node:http` server on a free loopback port instead (before: heading
  inside the frame; after: `ERR_BLOCKED_BY_RESPONSE`, no heading).
- The e2e `urls.spec.ts` was also run locally (24 passed) with a scratch config against `next start` only (browser path override; no API); `make e2e` in CI is still to run.
Commands (all exit 0): `pnpm exec eslint --max-warnings 0 .`; `pnpm exec prettier --check .`; `pnpm -r run typecheck`; `pnpm exec tsc -p tests/e2e`;
`pnpm -r run test` (web 169 files, 4900 tests passed; ui 278); `pnpm --filter @aibos/web build` (ok, before docs/comment-only edits); unit-before.txt: 31 failed, 324 passed on unchanged code.
Not run: `make imports`/pytest/mypy (uv 0.11.32 here, repo pins 0.12.16; no Python touched), `make e2e`, `make verify`, `make contracts` (no route changed).
Open: none for the owner. Outcome draft: add "trailing-slash 308 has no framing headers" to the accepted gap note if a gotchas line is wanted.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
