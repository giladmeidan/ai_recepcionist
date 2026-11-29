import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { MIN_PASSWORD_LENGTH } from "./password-rules";

// The web's minimum and Auth's must not drift: a web minimum below Auth's would show
// "weak password" text only after a round trip, one above it would refuse what Auth accepts.
// `supabase/config.jsonc` is read only here, never changed.
describe("MIN_PASSWORD_LENGTH", () => {
  it("equals auth.minimum_password_length in supabase/config.jsonc", () => {
    const config = readFileSync(
      new URL("../../../../supabase/config.jsonc", import.meta.url),
      "utf8",
    );
    const value = /"minimum_password_length"\s*:\s*(\d+)/.exec(config)?.[1];
    expect(value, "minimum_password_length not found in supabase/config.jsonc").toBeDefined();
    expect(MIN_PASSWORD_LENGTH).toBe(Number(value));
  });
});
