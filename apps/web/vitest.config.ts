import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// `server-only` is the guard that fails the build when a client component imports a server module.
// Next resolves it itself; the tests use the empty version that ships with Next.
const serverOnly = createRequire(import.meta.url).resolve("next/dist/compiled/server-only/empty");

// `next/font/google` is empty outside the Next compiler; the tests use a stand-in.
const nextFontGoogle = fileURLToPath(
  new URL("src/test-support/next-font-google.ts", import.meta.url),
);

export default defineConfig({
  oxc: { jsx: { runtime: "automatic" } },
  resolve: { alias: { "server-only": serverOnly, "next/font/google": nextFontGoogle } },
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
    // next-intl imports "next/navigation" without the .js Node's ESM resolver needs; vite resolves it.
    server: { deps: { inline: ["next-intl"] } },
  },
});
