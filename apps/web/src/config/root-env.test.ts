import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { loadRootEnv, ROOT_ENV_ALLOWLIST } from "./root-env";

let dir: string;
let file: string;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "root-env-"));
  file = join(dir, ".env");
});

afterEach(() => {
  rmSync(dir, { recursive: true, force: true });
});

describe("loadRootEnv", () => {
  it("loads an allowlisted key", () => {
    writeFileSync(file, "APP_ENV=local\n");
    const env: Record<string, string | undefined> = {};
    expect(loadRootEnv({ file, env })).toEqual(["APP_ENV"]);
    expect(env.APP_ENV).toBe("local");
  });

  it("does not load secrets that sit in the same file", () => {
    writeFileSync(
      file,
      [
        "APP_ENV=local",
        "ANTHROPIC_API_KEY=fake-anthropic",
        "SUPABASE_SECRET_KEY=fake-supabase",
        "DATABASE_URL=postgres://fake",
        "JWT_SECRET=fake-jwt",
      ].join("\n"),
    );
    const env: Record<string, string | undefined> = {};
    loadRootEnv({ file, env });
    expect(Object.keys(env)).toEqual(["APP_ENV"]);
  });

  it("keeps secrets out of the default allowlist", () => {
    for (const key of ["SUPABASE_SECRET_KEY", "DATABASE_URL", "ANTHROPIC_API_KEY", "JWT_SECRET"]) {
      expect(ROOT_ENV_ALLOWLIST).not.toContain(key);
    }
  });

  it("allows exactly the keys the web app reads", () => {
    expect(ROOT_ENV_ALLOWLIST).toEqual([
      "APP_ENV",
      "SUPABASE_URL",
      "SUPABASE_PUBLISHABLE_KEY",
      "API_BASE_URL",
    ]);
  });

  it("is not an error when the file is missing, and loads nothing", () => {
    const env: Record<string, string | undefined> = {};
    expect(loadRootEnv({ file: join(dir, "missing.env"), env })).toEqual([]);
    expect(env).toEqual({});
  });

  it("does not override a value that is already set", () => {
    writeFileSync(file, "APP_ENV=from-file\n");
    const env: Record<string, string | undefined> = { APP_ENV: "from-shell" };
    expect(loadRootEnv({ file, env })).toEqual([]);
    expect(env.APP_ENV).toBe("from-shell");
  });

  it("handles comments and quoted values", () => {
    writeFileSync(file, '# a comment\nAPP_ENV="quoted value" # trailing\n');
    const env: Record<string, string | undefined> = {};
    loadRootEnv({ file, env });
    expect(env.APP_ENV).toBe("quoted value");
  });
});
