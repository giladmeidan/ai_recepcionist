import { describe, expect, it } from "vitest";
import { describeEnvelope } from "./envelope";

const body = (code: unknown, requestId: unknown) => ({
  error: { code, message: "x", request_id: requestId },
});

describe("describeEnvelope", () => {
  it("names a plain code and request id", () => {
    expect(describeEnvelope(body("auth_unavailable", "req-123.A_b"))).toBe(
      "code=auth_unavailable request_id=req-123.A_b",
    );
  });

  it.each([
    ["a newline", "x\n[web] forged line"],
    ["a carriage return", "x\rforged"],
    ["a control character", "x\u0000y"],
    ["a space", "two words"],
    ["an escape sequence", "\u001b[31mred"],
    ["a line separator", "x\u2028y"],
    ["a non-ASCII letter", "קוד"],
    ["an empty string", ""],
    ["65 characters", "a".repeat(65)],
    ["a number", 5],
    ["null", null],
    ["an object", { a: 1 }],
  ])("logs %s as a dash, never as itself", (_name, value) => {
    expect(describeEnvelope(body(value, "ok"))).toBe("code=- request_id=ok");
    expect(describeEnvelope(body("ok", value))).toBe("code=ok request_id=-");
  });

  it("accepts 64 characters", () => {
    expect(describeEnvelope(body("a".repeat(64), "b"))).toBe(`code=${"a".repeat(64)} request_id=b`);
  });

  it.each([null, undefined, 5, "x", {}, { error: null }, { error: "x" }])(
    "gives dashes for a body with no envelope (%j)",
    (value) => {
      expect(describeEnvelope(value)).toBe("code=- request_id=-");
    },
  );
});
