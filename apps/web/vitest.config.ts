import { createRequire } from "node:module";
import { defineConfig } from "vitest/config";

// `server-only` is the guard that fails the build when a client component imports a server module.
// Next resolves it itself; the tests use the empty version that ships with Next.
const serverOnly = createRequire(import.meta.url).resolve("next/dist/compiled/server-only/empty");

export default defineConfig({
  oxc: { jsx: { runtime: "automatic" } },
  resolve: { alias: { "server-only": serverOnly } },
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
    // next-intl imports "next/navigation" without the .js Node's ESM resolver needs; vite resolves it.
    server: { deps: { inline: ["next-intl"] } },
  },
});
