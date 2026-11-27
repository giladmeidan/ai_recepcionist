import path from "node:path";
import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";
import { loadRootEnv } from "./src/config/root-env";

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
  skipProxyUrlNormalize: true,
};

export default createNextIntlPlugin()(nextConfig);
