# web

Next.js 16 (App Router) + React 19 + TypeScript + Tailwind 4 + next-intl. Hebrew, right-to-left,
is the default; English, left-to-right, is at `/en`. The shared components come from
[`@aibos/ui`](../../packages/ui/README.md).

T004 delivers the shell only: a header (product name, language switch), one heading and one line,
plus the not-found, error and loading states. Sign-in is T007; real screens come after.

## Run it

From the repo root, with Node 24 (`nvm use`):

```sh
pnpm --filter @aibos/web dev      # http://127.0.0.1:3000 (Hebrew), http://127.0.0.1:3000/en
pnpm --filter @aibos/web build    # production build
pnpm --filter @aibos/web start    # serve the build on 127.0.0.1:3000
```

Next.js telemetry is off (owner decision, 2026-11-28): every `next` script in `package.json` starts with `NEXT_TELEMETRY_DISABLED=1`, a test fails if one loses it, and `next.config.ts` sets it as a fallback for `build` and `dev` when you run `pnpm exec next ...` directly. `pnpm exec next telemetry status` run directly still says Enabled; run it as `NEXT_TELEMETRY_DISABLED=1 pnpm exec next telemetry status`.

The server listens on the loopback address only, so nobody else on the network can reach it.
`make verify` runs lint, `tsc` and the unit tests for this package, and its last stage, `build`, runs `next build` (`make build`).

## How it is put together

| Path                                                                               | What it is                                                                                                                                                                                                 |
| ---------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/i18n/routing.ts`                                                              | The locales (`he` default, `en`), as-needed prefix (`/` is Hebrew, `/en` is English), browser language ignored, no locale cookie.                                                                          |
| `src/i18n/request.ts`, `navigation.ts`, `direction.ts`, `locale.ts`, `messages.ts` | Locale per request, locale-aware `Link` helpers, `dir` for a locale, locale from a header or a path (for files outside the provider), and the catalogues imported directly.                                |
| `src/proxy.ts`, `proxy-paths.ts`                                                   | The proxy (Next 16 calls `middleware` `proxy`): malformed-URL rewrite, static-file early return, then next-intl's routing. T007 adds the session refresh here. `proxy-paths.ts` holds the pure path logic. |
| `messages/he.json`, `messages/en.json`                                             | Every user-facing string. Same keys in both; a test fails otherwise. `src/global.d.ts` types the keys, so an unknown key is a `tsc` error.                                                                 |
| `src/app/[locale]/`                                                                | Layout (`<html lang dir>`), the shell page and `loading.tsx` under `(shell)/`, `not-found.tsx`, `error.tsx`.                                                                                               |
| `src/app/global-not-found.tsx`, `global-error.tsx`                                 | Render outside the layout, with their own `<html lang dir>`: the 404 for a URL no route matches, and the failure of the layout itself.                                                                     |
| `src/components/`                                                                  | `app-shell` (header and centred column), `locale-switch`, `not-found-view`, `error-view`.                                                                                                                  |
| `src/config/root-env.ts`                                                           | Reads the repo-root `.env` and copies only allowlisted keys (today `APP_ENV`) into the process.                                                                                                            |

## Rules these files rely on

- No hard-coded text in components: ESLint fails on it (`eslint.config.mjs`). Put the string in
  both message files and use `t("key")`.
  - **Caught:** JSX text with a letter; `{"text"}` and template literals; strings in the branches of
    `a ? "x" : "y"`, `a && "x"`, `"x" + y`; string values of `alt`, `title`, `placeholder`, `label`,
    `aria-*` text attributes, a list of common text props on our own components (`heading`,
    `description`, `message`, `text`, `caption`, `tooltip`, `hint`...), and `value` on `input` and
    `button`; `title` and `description` in `export const metadata` and in what `generateMetadata`
    returns directly.
  - **Not caught:** a string held in a variable and rendered as `{text}`; a text prop whose name is not
    on that list; strings in `.ts` files (the rule only reads `.tsx` and `.jsx`); text with no letter.
    Review for these.
- No physical direction classes (`ml-`, `pr-`, `left-`, `text-left`, `float-left`, `rounded-l`,
  `border-r`, `scroll-ml-`...) and no physical properties (`margin-left`, `left:`, `marginLeft`...):
  `src/physical-classes.test.ts` fails on them in `apps/web/src` and `packages/ui/src`. Use `ms-`,
  `pe-`, `inset-s-`, `text-start`, `rounded-s`, `border-e`, `float-start`. A class assembled from
  pieces at run time, and `style={{ left: 0 }}`, are not caught.
- No `apps/web/.env*` file: there is one `.env` at the repo root, and only allowlisted keys reach
  this app. To expose a new variable, add it to `ROOT_ENV_ALLOWLIST` in `src/config/root-env.ts`.

## Routing details worth knowing

- The proxy skips only `/api/`, `/trpc/`, `/_next/` and `/_vercel/` (the matcher in `src/proxy.ts`).
  Those paths get no locale: an unknown `/api/x` is answered by `global-not-found` in Hebrew. For
  everything else the proxy function runs, in this order:
  1. A path that cannot be decoded (`/%ZZ`, `/en/%ZZ`, `/%ZZ.txt`), or that decodes to a control
     character (`/%00`, `/%0A`, `/a%09b`), is rewritten to a path no route matches (`/he/%25ZZ`,
     `/en/%25ZZ`, `/he/%2500`), so it shows the not-found page with status 404, in English under
     `/en` and in Hebrew otherwise. Without this next-intl hands an undecodable path to Next, which
     answers 400 in dev and a plain-text 500 under `next start`. For a control character, next-intl
     itself removes tab, LF and CR from the decoded path (`/a%09b` would be served as `/ab`), and
     the URL parser in its `new URL(...)` strips C0 controls at the ends (`/%00` would be served as
     the home page). The rewrite is not a redirect, and its target always starts with `/he/` or
     `/en/` on the same origin. It is built from the raw request URL, not from `request.nextUrl`,
     which names `localhost` under `-H 127.0.0.1` and would make Next fetch the target from
     "another host".
  2. A path that ends in a static-file extension (`.ico`, `.png`, `.txt`, `.json`... see
     `src/proxy-paths.ts`) goes straight through: a file in `public/` is served, and a missing one
     (`/foo.txt`, `/en/x.json`) gets the same not-found page as any other unknown URL. Add an
     extension to `proxy-paths.ts` when a new kind of file goes into `public/`. Other dotted paths
     (`/users/jane.doe`) are not files and are handled in step 3. The session refresh T007 adds to
     the proxy goes after steps 1 and 2.
  3. Everything else goes to next-intl.
- `export const dynamicParams = false` in `[locale]/layout.tsx` makes `he` and `en` the only valid
  first segments. A one-segment path the proxy lets through, such as `/robots.txt`, would otherwise
  match `[locale]` and hit the layout's `notFound()`, which gives the empty error shell described
  below; now it gets `global-not-found` like any other unknown URL. It is not available with
  `cacheComponents`: turning that on brings the empty shell back for those paths. In Next 16.4.6 it
  applies to the whole `[locale]` route tree (`next/dist/build/static-paths/app.js:708-711`): a future
  child page with its own `generateStaticParams` will 404 every param it did not generate, and its own
  `dynamicParams = true` cannot undo it.
- For such a one-segment static-file path (`/robots.txt`) Next runs the proxy twice per request, under
  `next start` as well as `next dev`. Anything T007 adds to the proxy must be safe to run twice and
  must go after the early returns. The session refresh is a convenience, not the auth gate: protected
  pages and route handlers check the session on the server. Only the warning is dev-only: in
  `next dev` such a request logs a `MaxListenersExceededWarning` from Next's dev error render; it is
  harmless.
- The language switch keeps the query string (`?x=1`), not the `#hash`. It reads `useSearchParams`,
  which in a prerendered page (`/he`, `/en`) needs a `<Suspense>` boundary or `next build` fails. The
  fallback is the same link without the query, so under `next start` the server HTML has `href="/"`
  and the browser adds the query after hydration; in `next dev` the server HTML already has it.
- A URL no route matches (`/anything`, `/en/anything`) gets `global-not-found`: status 404, `lang`,
  `dir`, title and text in the server HTML. This needs `experimental.globalNotFound` in
  `next.config.ts`.
- A page that calls `notFound()` itself shows `[locale]/not-found.tsx`. In Next 16.4.6 the server
  HTML of that response is an empty error shell (`<html id="__next_error__">`) and the browser
  renders the page after loading the script; without JavaScript it is blank. A page under `(shell)/`
  that calls `notFound()` answers 200 instead of 404 because `loading.tsx` wraps it. Keep
  `notFound()` for rare cases, or show a "not found" state in the page itself.
- `next.config.ts` sets `skipProxyUrlNormalize` because, with `-H 127.0.0.1`, Next otherwise sees
  next-intl's rewrite from `/` to `/he` as a request to another host and redirects `/` to itself.
  See `docs/references/web-i18n-rtl.md`.
- When Next is upgraded, revisit `experimental.globalNotFound` and `skipProxyUrlNormalize`: check
  whether each is still needed and still behaves the same.
