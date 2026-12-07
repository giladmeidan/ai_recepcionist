import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CODE_EXPIRY_S, CODE_LENGTH, CODE_RESEND_S } from "./code";

// The web's constants and Auth's must not drift (as password-rules.test.ts does for the minimum
// length): a countdown shorter than `max_frequency` would offer a resend Auth refuses quietly, a
// code length other than 6 would make the form's check refuse every code, and the wording of an
// expired code depends on `otp_expiry`. `supabase/config.jsonc` and the template are read only here.
const root = new URL("../../../../", import.meta.url);
const config = readFileSync(new URL("supabase/config.jsonc", root), "utf8");
// The `auth.email` block: from `"email": {` to its first closing brace at the same indent.
const email = /\n {4}"email": \{([\s\S]*?)\n {4}\},/.exec(config)?.[1];
const read = (pattern: RegExp) => pattern.exec(email ?? "")?.[1];

describe("auth.email in supabase/config.jsonc (T214)", () => {
  it("has the block", () => {
    expect(email, "auth.email not found").toBeDefined();
  });

  it("otp_expiry is CODE_EXPIRY_S", () => {
    expect(Number(read(/^\s*"otp_expiry"\s*:\s*(\d+)/m))).toBe(CODE_EXPIRY_S);
  });

  it("otp_length is CODE_LENGTH", () => {
    expect(Number(read(/^\s*"otp_length"\s*:\s*(\d+)/m))).toBe(CODE_LENGTH);
  });

  it("max_frequency is CODE_RESEND_S seconds", () => {
    expect(read(/^\s*"max_frequency"\s*:\s*"([^"]+)"/m)).toBe(`${CODE_RESEND_S}s`);
  });

  it("the magic_link template has a subject and a file that exists", () => {
    const block = /"magic_link"\s*:\s*\{([^}]*)\}/.exec(email ?? "")?.[1];
    expect(block, "template.magic_link not found").toBeDefined();
    expect(/"subject"\s*:\s*"([^"]+)"/.exec(block!)?.[1]).toBe(
      "קוד הכניסה שלכם | Your sign-in code",
    );
    const path = /"content_path"\s*:\s*"\.\/(supabase\/templates\/magic_link\.html)"/.exec(
      block!,
    )?.[1];
    expect(path, "content_path").toBe("supabase/templates/magic_link.html");
    expect(existsSync(new URL(path!, root))).toBe(true);
  });
});

describe("supabase/templates/magic_link.html (T214)", () => {
  const html = readFileSync(new URL("supabase/templates/magic_link.html", root), "utf8");

  it("prints the code and holds no link", () => {
    expect(html).toContain("{{ .Token }}");
    expect(html).not.toContain("ConfirmationURL");
    expect(html).not.toContain("TokenHash");
    expect(html).not.toMatch(/href=|https?:\/\//i);
  });

  it("is Hebrew first, then English, and says how long the code works", () => {
    expect(html.search(/[א-ת]/)).toBeLessThan(html.indexOf("Your sign-in code"));
    expect(html).toContain(`${CODE_EXPIRY_S / 60} דקות`);
    expect(html).toContain(`${CODE_EXPIRY_S / 60} minutes`);
  });
});
