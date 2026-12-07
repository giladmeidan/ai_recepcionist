import path from "node:path";
import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";
import { loadRootEnv } from "./src/config/root-env";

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
};

export default createNextIntlPlugin()(nextConfig);
