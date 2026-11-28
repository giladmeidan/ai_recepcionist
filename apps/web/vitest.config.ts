import { defineConfig } from "vitest/config";

export default defineConfig({
  oxc: { jsx: { runtime: "automatic" } },
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
    // next-intl imports "next/navigation" without the .js Node's ESM resolver needs; vite resolves it.
    server: { deps: { inline: ["next-intl"] } },
  },
});
