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

The server listens on the loopback address only, so nobody else on the network can reach it.
`make verify` runs lint, `tsc` and the unit tests for this package; it does not run `next build`.

## How it is put together

| Path | What it is |
|---|---|
| `src/i18n/routing.ts` | The locales (`he` default, `en`), as-needed prefix (`/` is Hebrew, `/en` is English), browser language ignored. |
| `src/i18n/request.ts`, `navigation.ts`, `direction.ts` | Locale per request, locale-aware `Link`, and `dir` for a locale. |
| `src/proxy.ts` | next-intl's routing proxy (Next 16 calls `middleware` `proxy`). T007 adds the session refresh here. |
| `messages/he.json`, `messages/en.json` | Every user-facing string. Same keys in both; a test fails otherwise. `src/global.d.ts` types the keys, so an unknown key is a `tsc` error. |
| `src/app/[locale]/` | Layout (`<html lang dir>`), the shell page under `(shell)/`, `not-found`, `error`, and the `[...rest]` catch-all that sends unknown paths to the localized not-found page. |
| `src/config/root-env.ts` | Reads the repo-root `.env` and copies only allowlisted keys (today `APP_ENV`) into the process. |

## Rules these files rely on

- No hard-coded text in components: ESLint fails on it (`eslint.config.mjs`). Put the string in
  both message files and use `t("key")`. A string held in a variable and rendered as `{text}` is not
  caught; do not do that.
- No physical direction classes (`ml-`, `pr-`, `left-`, `text-left`, `rounded-l`, `border-r`...):
  `src/physical-classes.test.ts` fails on them. Use `ms-`, `pe-`, `inset-s-`, `text-start`,
  `rounded-s`, `border-e`.
- No `apps/web/.env*` file: there is one `.env` at the repo root, and only allowlisted keys reach
  this app. To expose a new variable, add it to `ROOT_ENV_ALLOWLIST` in `src/config/root-env.ts`.

## Known limits (Next 16.4.6)

- The not-found page for an unknown path answers HTTP 404, but the HTML Next sends is an empty
  error shell (`<html id="__next_error__">`); the browser renders the localized page after loading
  the script. Without JavaScript the page is blank.
- `next.config.ts` sets `skipProxyUrlNormalize` because, with `-H 127.0.0.1`, Next otherwise sees
  next-intl's rewrite from `/` to `/he` as a request to another host and redirects `/` to itself.
