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
`make verify` runs lint, `tsc` and the unit tests for this package; it does not run `next build`.

## How it is put together

| Path | What it is |
|---|---|
| `src/i18n/routing.ts` | The locales (`he` default, `en`), as-needed prefix (`/` is Hebrew, `/en` is English), browser language ignored, no locale cookie. |
| `src/i18n/request.ts`, `navigation.ts`, `direction.ts`, `locale.ts`, `messages.ts` | Locale per request, locale-aware `Link` helpers, `dir` for a locale, locale from a header or a path (for files outside the provider), and the catalogues imported directly. |
| `src/proxy.ts` | next-intl's routing proxy (Next 16 calls `middleware` `proxy`). T007 adds the session refresh here. |
| `messages/he.json`, `messages/en.json` | Every user-facing string. Same keys in both; a test fails otherwise. `src/global.d.ts` types the keys, so an unknown key is a `tsc` error. |
| `src/app/[locale]/` | Layout (`<html lang dir>`), the shell page and `loading.tsx` under `(shell)/`, `not-found.tsx`, `error.tsx`. |
| `src/app/global-not-found.tsx`, `global-error.tsx` | Render outside the layout, with their own `<html lang dir>`: the 404 for a URL no route matches, and the failure of the layout itself. |
| `src/components/` | `app-shell` (header and centred column), `locale-switch`, `not-found-view`, `error-view`. |
| `src/config/root-env.ts` | Reads the repo-root `.env` and copies only allowlisted keys (today `APP_ENV`) into the process. |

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

- The proxy skips `/api/`, `/trpc/`, `/_next/`, `/_vercel/` and paths that end in a static-file
  extension (`.ico`, `.png`, `.txt`, `.json`... see `src/proxy.ts`). Those paths get no locale: an
  unknown `/api/x` is answered by `global-not-found` in Hebrew, and an unknown `/foo.txt` by a bare
  404 shell. Other dotted paths (`/users/jane.doe`) are matched. Add an extension to the matcher when
  a new kind of file goes into `public/`.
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
