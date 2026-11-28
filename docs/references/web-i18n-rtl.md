# Web i18n + Hebrew RTL: Next.js App Router, next-intl, Tailwind, shadcn/ui, Playwright, Supabase SSR

Last verified: 2026-11-28 (T004 fix pass: routing, 404 and dev-server findings below were run on Next 16.4.6 and next-intl 4.16.2; the Supabase SSR lines marked T028 were checked in that task against `@supabase/ssr` 0.12.7 and `@supabase/auth-js` 2.119.2)

## Use this when
Building or reviewing the Hebrew-first (`he`, RTL) Next.js web UI, its locale routing, fonts, component library, E2E tests, and Supabase session handling.

## Verified facts
- Current npm `next` = 16.4.6; `react` = 19.3.1 (npm "latest" tags). [registry next](https://registry.npmjs.org/next/latest), [registry react](https://registry.npmjs.org/react/latest)
- Next 16 peer deps accept react/react-dom `^18.2.0 || ^19.0.0`; Next 16 App Router ships on React 19.2 features (canary channel). [registry next](https://registry.npmjs.org/next/latest), [upgrade guide](https://nextjs.org/docs/app/guides/upgrading/version-16)
- Next 16 minimums: Node.js 20.9+, TypeScript 5.1+. Turbopack is default for `next dev` and `next build`; a custom `webpack` config makes `next build` fail unless you pass `--webpack` or `--turbopack`. [upgrade guide](https://nextjs.org/docs/app/guides/upgrading/version-16)
- `middleware` is renamed `proxy`: file `proxy.ts`, export `proxy`. `proxy` runs on the `nodejs` runtime only (not configurable); keep `middleware` if you need `edge`. Codemod: `npx @next/codemod@canary upgrade latest`. [upgrade guide](https://nextjs.org/docs/app/guides/upgrading/version-16)
- Next 16 removed sync access to `cookies()`, `headers()`, `params`, `searchParams`; all must be awaited. `next lint` is removed. [upgrade guide](https://nextjs.org/docs/app/guides/upgrading/version-16)
- Current npm `next-intl` = 4.16.2; peer deps allow next `^12 ... ^16` and react up to `^19`. [registry next-intl](https://registry.npmjs.org/next-intl/latest)
- next-intl setup: `defineRouting({locales, defaultLocale})` in `src/i18n/routing.ts`; `createMiddleware(routing)` exported from `src/proxy.ts` (Next 16+) or `middleware.ts` (older); matcher `'/((?!api|trpc|_next|_vercel|.*\\..*).*)'`. [next-intl setup](https://next-intl.dev/docs/routing/setup)
- next-intl navigation: `createNavigation(routing)` returns `Link, redirect, usePathname, useRouter, getPathname`. [next-intl setup](https://next-intl.dev/docs/routing/setup)
- next-intl layouts live under `app/[locale]/`; validate with `hasLocale(routing.locales, locale)` then `notFound()`; with `next/root-params` (below) `setRequestLocale` is not needed; add `generateStaticParams` returning `routing.locales.map(locale => ({locale}))` for static rendering. [next-intl setup](https://next-intl.dev/docs/routing/setup)
- `src/i18n/request.ts` (`getRequestConfig`) on the docs page reads the locale via `next/root-params` (documented as on by default in Next 16.3+), with `hasLocale` fallback to `notFound()`. The same page now calls `setRequestLocale` legacy (still supported). T004 uses root-params and prerenders `/he` and `/en` statically. [next-intl setup](https://next-intl.dev/docs/routing/setup)
- `localePrefix`: `'always'` (default, `/he/about`), `'as-needed'` (default locale unprefixed, `/about`; `/he/about` redirects to `/about`), `'never'` (no prefix; alternate links disabled). Per-locale `prefixes` allowed. [next-intl routing config](https://next-intl.dev/docs/routing/configuration)
- Detection: by default locale comes from `accept-language` plus a `NEXT_LOCALE` cookie; `localeDetection: false` makes URL the only source; `localeCookie` can be renamed, given `maxAge`, or disabled; `alternateLinks: false` removes hreflang Link header. [next-intl routing config](https://next-intl.dev/docs/routing/configuration)
- `NextIntlClientProvider` sends all messages to client components by default; `messages={null}` sends none; nested providers can send a subset. Docs layout example sets only `<html lang={locale}>`. [next-intl server/client](https://next-intl.dev/docs/environments/server-client-components)
- Composing next-intl with auth: call `handleI18nRouting(request)` first, continue only if `response.ok`, then run auth logic and return the response (or a redirect). [next-intl middleware](https://next-intl.dev/docs/routing/middleware)
- Tailwind latest = 4.3.5 (npm and GitHub releases). [registry tailwindcss](https://registry.npmjs.org/tailwindcss/latest), [releases](https://github.com/tailwindlabs/tailwindcss/releases)
- Tailwind v4 logical utilities: `ms-*`/`me-*` (margin-inline-start/end), `ps-*`/`pe-*` (padding-inline-start/end); they flip under `dir="rtl"`. [margin](https://tailwindcss.com/docs/margin), [padding](https://tailwindcss.com/docs/padding)
- Tailwind positional logical utilities are now documented as `inset-s-*`/`inset-e-*` (inset-inline-start/end). Release notes call `start-*`/`end-*` "legacy" (v4.3.0 fix: valueless legacy `start`/`end` no longer generate CSS; v4.2.3 canonicalization migrates `start-*` to `inset-s-*`). [top-right-bottom-left](https://tailwindcss.com/docs/top-right-bottom-left), [releases](https://github.com/tailwindlabs/tailwindcss/releases)
- `rtl:` and `ltr:` variants compile to `&:where(:dir(rtl), [dir="rtl"], [dir="rtl"] *)`; docs say they matter only if you support both directions. [variants](https://tailwindcss.com/docs/hover-focus-and-other-states)
- shadcn/ui has official RTL support (changelog entry January 2026): set `rtl: true` in `components.json`; `shadcn init --rtl` / `create --rtl` for new projects; `shadcn migrate rtl [path]` for existing `ui` dir. CLI converts `left/right` to `start/end`, `ml/pr` to `ms/pe`, `text-left` to `text-start`, flips icons with `rtl:rotate-180`. [RTL changelog](https://ui.shadcn.com/docs/changelog/2026-01-rtl), [RTL docs](https://ui.shadcn.com/docs/rtl)
- shadcn RTL limits: auto-transform applies to projects made with `shadcn create` using newer styles (e.g. `base-nova`, `radix-nova`); other styles need the migration guide; Calendar, Pagination, Sidebar need manual migration; known `tw-animate-css` issue with logical slide utilities, so pass a `dir` prop to portal elements (popovers, tooltips). [RTL docs](https://ui.shadcn.com/docs/rtl)
- `next/font/google` self-hosts fonts at build time (no browser requests to Google); non-variable fonts require `weight`; `subsets` selects preloaded subsets; `variable` option exposes a CSS variable for Tailwind via `@theme inline`. [Next font docs](https://nextjs.org/docs/app/api-reference/components/font)
- Hebrew subset present in Next's font data: Heebo (100-900, variable), Assistant (200-800, variable), Rubik (300-900, variable), Noto Sans Hebrew (100-900, variable), Noto Serif Hebrew (100-900, variable), Frank Ruhl Libre (300-900, variable), Secular One (400 only). [font-data.json](https://raw.githubusercontent.com/vercel/next.js/canary/packages/font/src/google/font-data.json)
- Playwright latest `@playwright/test` = 1.65.1. [registry playwright](https://registry.npmjs.org/@playwright/test/latest)
- Playwright: `use: { locale: 'he-IL' }` (also per-test `test.use`), device presets via `devices['iPhone 13']` spread into a project; `isMobile` controls viewport meta and touch. [emulation](https://playwright.dev/docs/emulation)
- Playwright assertions: `expect(locator).toHaveCSS('direction','rtl')`, `toHaveAttribute('dir','rtl')`, `toHaveScreenshot()` (options include `maxDiffPixels`, `mask`, `animations`, `stylePath`). [LocatorAssertions](https://playwright.dev/docs/api/class-locatorassertions)
- Playwright screenshot baselines are OS/browser dependent; generate and run them in the same environment; update with `--update-snapshots`. [snapshots](https://playwright.dev/docs/test-snapshots)
- `@supabase/ssr` latest = 0.12.7 (peer `@supabase/supabase-js ^2.114.0`). [registry ssr](https://registry.npmjs.org/@supabase/ssr/latest)
- Supabase Next.js env vars: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. [Supabase SSR Next.js](https://supabase.com/docs/guides/auth/server-side/nextjs)
- `createServerClient(url, key, {cookies:{getAll,setAll}})` per request on the server; `createBrowserClient(url,key)` is a singleton in the browser. [Supabase SSR Next.js](https://supabase.com/docs/guides/auth/server-side/nextjs)
- Supabase guidance: `getClaims()` to verify identity and protect pages/data (verifies JWT signature, refreshes near expiry); `getUser()` for a fresh user record (network call); `getSession()` only for the raw token, never trusted in server code or proxy. [Supabase SSR Next.js](https://supabase.com/docs/guides/auth/server-side/nextjs)
- Supabase session refresh happens in `proxy.ts` (Next 16) calling `getClaims()`; on Next 15 and earlier a `proxy.ts` is never called, use `middleware.ts`. Return the `supabaseResponse` that `setAll` last built; if returning a different response, copy cookies and `cache-control`/`expires`/`pragma` onto it first. [Supabase creating a client](https://supabase.com/docs/guides/auth/server-side/creating-a-client?framework=nextjs)

- **T028, checked against the installed packages and a real local stack (2026-11-28).**
  - `@supabase/ssr` 0.12.7: `createServerClient` takes `getAll` and `setAll(cookies, headers)`; the `get`/`set`/`remove` form is deprecated. `headers` carries `Cache-Control`, `Expires` and `Pragma` and only arrives with the first cookie write of a client, so make one client per request. Cookie defaults are `httpOnly: false`, `sameSite: "lax"`, `path: "/"`, `maxAge` 400 days; `cookieOptions` is merged over them. The cookie is `sb-<first label of the host>-auth-token` (`sb-127-auth-token` for `127.0.0.1`), the value is `base64-` plus the base64url of the session JSON, chunked as `.0`, `.1` past about 3180 characters.
  - `getClaims()` returns `{ data: null, error: null }` when there is no session, and `{ error }` for a token it rejects. For a token with a `kid` that matches a real key but an `alg` other than RS256 or ES256 (for example `none`), `getAlgorithm` throws a plain `Error` and `getClaims()` rethrows it, so a caller must treat a throw as "not signed in". A token with no `kid`, an HS algorithm, or an unknown `kid` is checked by `getUser()` (a network call to Auth). Seen on the stack: a re-signed ES256 token gives `bad_jwt` (403), `alg` `none` gives a plain `Error`, an HS256 token gives `invalid_jwt` (400), an expired token with a made-up refresh token gives `validation_failed` (400); none gives a 500 when the caller fails closed.
  - `signOut({ scope: "local" })` removes this browser's session before calling Auth, so it works with Auth down; the default `global` returns an error and keeps the user signed in when offline.
  - The proxy order "refresh, then next-intl" works: next-intl copies the request headers into its rewrite and `next` responses, and `request.cookies.set` rewrites the `cookie` header, so the page rendered in the same request sees the refreshed cookie (`x-middleware-request-cookie`). A next-intl redirect carries no request headers, so only the cookies and the cache headers need copying onto it.
  - A redirect thrown by a page that sits under a `loading.tsx` arrives after the loading shell, as a 200 with `<meta http-equiv="refresh">`. A redirect thrown by a layout above it is a real 307. This task puts the session check in the layout of `/account` (and in the page).
  - A Next server action refuses a request whose `Origin` host differs from `x-forwarded-host` or `host`: "Invalid Server Actions request", status 500, the action does not run. A form with a server action also works without JavaScript (a multipart POST with `$ACTION_*` fields).

## Recommended approach for this project
- Pin Next 16.x + React 19.x, Node 20.9+; use `proxy.ts` (not `middleware.ts`) and run the codemod only if migrating.
- next-intl: `locales: ['he', 'en']`, `defaultLocale: 'he'`, `localePrefix: 'as-needed'` (clean Hebrew URLs) or `'always'` if SEO/hreflang symmetry is preferred; decide once, since it changes every link.
- In `app/[locale]/layout.tsx`: validate with `hasLocale`, set `<html lang={locale} dir={locale === 'he' ? 'rtl' : 'ltr'}>`, wrap in `NextIntlClientProvider`.
- Chain a single `proxy.ts`. T028 refreshes first (after the early returns), then runs next-intl, then copies the Supabase cookies and cache headers onto whatever next-intl returned (a rewrite, a `next` or a redirect); refreshing first lets the page in the same request see the new cookie. The proxy never redirects on the session: pages and actions check it themselves. Supabase's stock order (next-intl first) also works but the page then sees the old cookie.
- Tailwind: use only logical utilities (`ms/me/ps/pe/text-start/inset-s/inset-e`); avoid `ml/mr/left/right`; use `rtl:` only for icons/transforms that cannot be logical.
- shadcn: initialize with `rtl: true` (`init --rtl`), and manually fix Calendar, Pagination, Sidebar; pass `dir` to portal-based components.
- Font: Heebo or Assistant (variable, hebrew + latin subsets) via `next/font/google` with `subsets: ['hebrew','latin']` and `variable`, mapped in `@theme inline`.
- Playwright: a `he-IL` project (desktop) and a mobile-device project; assert `html[dir=rtl]`, `lang=he`, `toHaveCSS('direction','rtl')`, and screenshot key screens with baselines generated in CI's OS.
- Auth checks on the server use `getClaims()`; use `getUser()` only where a fresh record is required.

## Gotchas
- **`next dev -H 127.0.0.1` with `localePrefix: 'as-needed'` loops (verified in T004).** Next rewrites every loopback host to `localhost` (`next/dist/server/web/next-url.js`), so next-intl's rewrite of `/` to `/he` is seen as a request to another host and `/` redirects to itself. Fix: `skipProxyUrlNormalize: true` in `next.config.ts`. `-H localhost` also works but binds only `[::1]` on macOS. With the flag, the proxy sees the raw incoming URL, and next-intl's `link` hreflang header echoes the request `Host` / `X-Forwarded-Host`; a deployment behind a shared cache needs a trusted host.
- **A thrown `notFound()` in a page renders an empty HTML shell in Next 16.4.6 (verified in T004, also in a fresh app).** The response is 404 but the body is `<html id="__next_error__">` and the browser renders the not-found UI after hydration. With a `loading.tsx` above the page the status is 200 instead (a soft 404). What does render on the server, with status 404, lang, dir and text: `app/global-not-found.tsx` (needs `experimental.globalNotFound: true`) for URLs no route matches. It is dynamic, so it can read the locale the next-intl proxy sets in the `x-next-intl-locale` request header. Use it, not a `[...rest]` catch-all, for unknown paths.
- Paths the proxy matcher skips (`/api/`, `/trpc/`, `/_next/`, `/_vercel/`) never get a locale. Static-file paths (`/robots.txt`, `/en/x.json`) and dotted paths such as `/users/jane.doe` are matched; `src/proxy.ts` returns the static-file ones early, so a one-segment one (`/robots.txt` would be `[locale]` = `robots.txt`) needs `export const dynamicParams = false` in the `[locale]` layout to reach global-not-found instead of the empty shell (verified in T015; not available with `cacheComponents`).
- **next-intl's middleware bails out on a path `decodeURI` cannot decode (`/%ZZ`) and leaves it to Next, which answers 400 in `next dev` and a plain-text 500 under `next start` in this App-Router-only build (verified in T015).** It also sets no `x-next-intl-locale`, so `/en/%ZZ` falls back to Hebrew. Handle it in the proxy first: rewrite to the locale-prefixed path with every `%` escaped as `%25` (an unmatched path, so global-not-found), building the URL from `new URL(request.url)`, not `request.nextUrl.clone()`, which names `localhost` under `-H 127.0.0.1` and makes Next fetch the rewrite from another host.
- **next-intl's `sanitizePathname` removes tab, LF and CR anywhere in a decoded path (verified in T018)**, and the WHATWG URL parser in the `new URL(path, request.url)` it builds the rewrite target with strips C0 controls and spaces at the ends. So a path that decodes to a control character (`/a%09b`, `/%00`) is served as a different page (`/ab`, `/`) unless the proxy rejects it first. `proxy-paths.ts` rewrites any decoded path containing a `\p{Cc}` character to the localized 404.
- `next dev` writes an `AGENTS.md` into the app folder unless `agentRules: false` is set in `next.config.ts`.
- A route-level `error.tsx` does not catch an error in the layout of its own segment; add `app/global-error.tsx` (it replaces the whole document, so it has no next-intl provider: import the catalogue directly).
- Docs fetched do not show `getMessages` usage; in server components `getMessages`/`useMessages` exist but verify in installed version (see Not verified).
- `localePrefix: 'never'` disables alternate links; combining it with cookie detection hurts SEO.
- Redirect responses from next-intl lose Supabase cookies unless copied; returning the wrong response signs users out.
- Tailwind `start-*`/`end-*` are legacy in 4.2/4.3; shadcn's own docs still say `start-*`/`end-*`. Prefer `inset-s/inset-e` on new code but expect `start-*` in generated shadcn code; check the installed Tailwind version builds them.
- Next 16 `proxy` is Node runtime only; Edge-specific code or libs need `middleware`.
- Playwright screenshots differ across OS; do not compare macOS baselines in Linux CI.
- `Noto Sans Hebrew` with `next/font` loads more subsets (cyrillic-ext, greek-ext); specify `subsets` explicitly. Secular One has only weight 400.
- Phone numbers, English names, and emails inside Hebrew text need `dir="ltr"`/`<bdi>` isolation (general bidi practice, not verified against a source here).
- **next-intl 4.16.2 gives one page for several spellings (verified in T024).** Its `new URL(...)` strips a trailing space, and its `getNormalizedPathname` matches the path with `(.*)`, which stops at U+2028 and U+2029. The proxy sends these paths to the 404 (T024). Other whitespace (NBSP, U+3000, BOM) is kept and is a distinct URL. Repeated slashes and backslashes get Next's own 308 before the proxy runs.

## Cost
- All packages above are free and open source (MIT-style licenses not re-verified). Google Fonts are self-hosted by `next/font` (no runtime cost). Supabase and hosting costs are outside this file.

## Not verified
- `getMessages()` signature and usage in next-intl 4.16 (the page I opened only lists it).
- Whether `next-intl` docs recommend a specific way to set `dir` (the pages fetched do not mention RTL/dir).
- Whether `fonts.google.com/specimen/*` pages list Hebrew (page text came back empty); Hebrew subset was confirmed only via Next's font-data.json.
- Tailwind `start-*`/`end-*` removal timeline beyond release-note mentions; I did not open the Tailwind upgrade guide.
- A Playwright-specific RTL testing guide does not exist in what I fetched; the RTL test pattern above is composed from verified API pieces, not from an official RTL guide.
- Exact current `createServerClient` proxy code sample (the page fetch returned a summary, not the full snippet). T028 did not copy it: it follows the facts above, and its proxy tests show the cookies and cache headers survive next-intl's three kinds of response.
- shadcn behavior on this project's chosen style (`new-york` vs `base-nova`/`radix-nova`).
- Licenses, pricing of Supabase, and whether Next 16.4.6 and next-intl 4.16.2 are mutually tested.

## Links
- Next.js 16 upgrade guide: https://nextjs.org/docs/app/guides/upgrading/version-16
- Next.js font module: https://nextjs.org/docs/app/api-reference/components/font
- next-intl routing setup: https://next-intl.dev/docs/routing/setup
- next-intl routing configuration: https://next-intl.dev/docs/routing/configuration
- next-intl proxy/middleware composition: https://next-intl.dev/docs/routing/middleware
- next-intl server/client components: https://next-intl.dev/docs/environments/server-client-components
- Tailwind margin: https://tailwindcss.com/docs/margin
- Tailwind variants (rtl/ltr): https://tailwindcss.com/docs/hover-focus-and-other-states
- shadcn/ui RTL: https://ui.shadcn.com/docs/rtl and https://ui.shadcn.com/docs/changelog/2026-01-rtl
- Playwright emulation: https://playwright.dev/docs/emulation
- Playwright snapshots: https://playwright.dev/docs/test-snapshots
- Playwright locator assertions: https://playwright.dev/docs/api/class-locatorassertions
- Supabase SSR Next.js: https://supabase.com/docs/guides/auth/server-side/nextjs
- Supabase creating a client: https://supabase.com/docs/guides/auth/server-side/creating-a-client?framework=nextjs
- Next font data: https://raw.githubusercontent.com/vercel/next.js/canary/packages/font/src/google/font-data.json
