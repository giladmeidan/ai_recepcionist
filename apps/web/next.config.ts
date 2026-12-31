import path from "node:path";
import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";
import { loadRootEnv } from "./src/config/root-env";
import { STATIC_FILE } from "./src/proxy-paths";

// Next telemetry is off (owner decision, 2026-11-28). The package.json scripts set this before
// `next` starts; this line is the fallback for a direct `pnpm exec next ...`. It only helps the
// commands that read the variable after this file loads: see apps/web/README.md.
process.env.NEXT_TELEMETRY_DISABLED ??= "1";

// Worktrees live inside the main checkout, so name the repo root instead of letting Next guess
// it from the nearest lockfile.
const repoRoot = path.resolve(import.meta.dirname, "../..");

// The one repo-root .env, allowlisted keys only (see src/config/root-env.ts).
loadRootEnv({ file: path.join(repoRoot, ".env") });

const nextConfig: NextConfig = {
  transpilePackages: ["@aibos/ui"],
  turbopack: { root: repoRoot },
  outputFileTracingRoot: repoRoot,
  // `next dev` would otherwise write an AGENTS.md into apps/web. Agent instructions live in the
  // repo's own CLAUDE.md and .claude/ rules.
  agentRules: false,
  // With `-H 127.0.0.1` Next otherwise sees next-intl's rewrite of `/` to `/he` as a request to
  // another host (it rewrites loopback hosts to `localhost`) and redirects `/` to itself.
  skipProxyUrlNormalize: true,
  // `next dev` writes a line for every request, with its query. The recovery callback's and the Google
  // callback's query hold the one-time `code`, the flow id and Auth's `error_description`, so those
  // requests are not logged (T092 S4, T215). `ignore` is matched against the request URL (path and
  // query), with or without a locale prefix. Production logs nothing of the kind; this only changes
  // the dev server.
  // It also writes a line for every server action with its arguments, which hold what people typed (the
  // details of a business, an email address): that line is off (T102 W1).
  logging: {
    incomingRequests: { ignore: [/^\/(?:(?:he|en)\/)?auth\/(?:recovery|google)(?:\?|$)/] },
    serverFunctions: false,
  },
  // Lets src/app/global-not-found.tsx render the 404 for URLs no route matches, on the server.
  experimental: { globalNotFound: true },
  // T228: the home page is rendered per request, and Next then no longer applies `dynamicParams = false` to
  // the one-segment path `/[locale]`, so a missing file (`/robots.txt`) would reach the home page's route and
  // get Next's bare 404. `afterFiles` runs after `public/` and the static routes and before the dynamic ones:
  // such a path is sent where no route matches, which is `global-not-found`.
  async rewrites() {
    return {
      beforeFiles: [],
      afterFiles: [
        {
          source: `/:file([^/]*${STATIC_FILE.source.replace(/\$$/, "")})`,
          destination: "/he/no-such-file",
        },
      ],
      fallback: [],
    };
  },
  // T038: no page can be framed by another site (clickjacking on the sign-in form first). Both headers
  // say the same thing, for browsers that read only one. Set here and not in `src/proxy.ts`: Next puts
  // these headers on the proxy's rewrite, `next` and redirect, `public/` files, `/_next/` assets, `/api/`
  // and 404s, while the proxy does not run for `/_next/` and `/api/`.
  // The gap: Next's own internal 308s (repeated slash `/en//sign-in`, trailing slash `/en/sign-in/`,
  // `/en/sign-in/.`, `/api/x/`) return before the header routes and carry neither header. Their target has
  // both, and a framed navigation follows the redirect to it, so the page is never shown in a frame.
  // A future page that must be embedded needs its own rule here.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
};

export default createNextIntlPlugin()(nextConfig);
