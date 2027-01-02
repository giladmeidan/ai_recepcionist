import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import { FAILURE_WORDS, failureWords, isUnclear, REFUSAL_OF, refusalOf } from "./failure";

// The contract's own lists, read from the committed OpenAPI document, so a code the API gains fails here
// until it has words.
const openapi = JSON.parse(
  readFileSync(
    join(import.meta.dirname, "../../../../packages/api-contracts/openapi.json"),
    "utf8",
  ),
) as {
  components: {
    schemas: {
      TurnView: { properties: { failure_code: { anyOf: { enum?: string[] }[] } } };
      ErrorCode: { enum: string[] };
    };
  };
};
const schemas = openapi.components.schemas;
const failureCodes: string[] =
  schemas.TurnView.properties.failure_code.anyOf.find((branch) => branch.enum)?.enum ?? [];
const errorCodes: string[] = schemas.ErrorCode.enum;

describe("the words for a failure", () => {
  it("has an entry for every failure code of the contract, and no other", () => {
    expect(Object.keys(FAILURE_WORDS).sort()).toEqual([...failureCodes].sort());
  });

  it.each([
    ["he", he],
    ["en", en],
  ])("%s has words for each of them", (_locale, catalogue) => {
    const words = catalogue.Playground.failure as Record<string, string>;
    for (const code of failureCodes) {
      expect(words[failureWords(code as never)], code).toBeTruthy();
    }
  });

  it("says something general for a code it does not know", () => {
    expect(failureWords("from_the_future" as never)).toBe("error");
    expect(failureWords(null)).toBe("error");
  });
});

// The tables as the owner reads them: a value moved to another code would tell the owner something false
// (a busy chat that "no longer exists"), and a test that only looks for a key would not notice.
describe("what each code means to the owner", () => {
  it("maps every failure code to its own words", () => {
    expect(FAILURE_WORDS).toEqual({
      model_overloaded: "busy",
      model_timeout: "slow",
      model_rate_limited: "busy",
      model_refused: "refused",
      model_truncated: "tooLong",
      model_invalid_output: "invalidOutput",
      model_unavailable: "unavailable",
      budget_exhausted: "budget",
      // T320: a customer's own limits are the WhatsApp channel's; the owner reads them as the usage cap.
      contact_budget: "budget",
      contact_parts: "budget",
      contact_cap: "budget",
      // T320: the same text again, not answered on purpose.
      duplicate: "refused",
      // T309: a paused WhatsApp chat's silent record.
      paused: "paused",
      model_error: "error",
      turn_timeout: "slow",
      too_many_steps: "tooManySteps",
      unconfirmed_action: "unconfirmedAction",
      interrupted: "interrupted",
      internal_error: "error",
    });
  });

  it("maps every refusal code to its own kind", () => {
    expect(REFUSAL_OF).toEqual({
      not_found: "gone",
      conversation_full: "full",
      turn_in_progress: "busy",
      receptionist_busy: "overloaded",
      model_unavailable: "modelUnavailable",
      not_published: "notPublished",
      draft_not_ready: "unavailable",
      unauthenticated: "signedOut",
      validation_error: "invalidText",
      bad_request: "invalidText",
      payload_too_large: "invalidText",
      request_too_large: "invalidText",
      rate_limited: "unavailable",
      business_limit_reached: "unavailable",
      forbidden: "unavailable",
      method_not_allowed: "unavailable",
      http_error: "unavailable",
      internal_error: "unavailable",
      database_unavailable: "unavailable",
      auth_unavailable: "unavailable",
      duplicate_entry: "unavailable",
      entry_limit_reached: "unavailable",
      undo_refused: "unavailable",
      proposal_decided: "unavailable",
      proposal_changed: "unavailable",
      proposal_incomplete: "unavailable",
      publish_refused: "unavailable",
      state_move_refused: "unavailable",
      none_refused: "unavailable",
      unavailable: "unavailable",
      file_empty: "unavailable",
      file_too_large: "unavailable",
      file_too_long: "unavailable",
      file_is_image: "unavailable",
      file_no_text: "unavailable",
      file_encrypted: "unavailable",
      file_type_unsupported: "unavailable",
      file_unreadable: "unavailable",
      upload_limit: "unavailable",
      address_invalid: "unavailable",
      website_in_progress: "unavailable",
      model_failed: "unavailable",
      preferences_suggest_busy: "unavailable",
      simulation_running: "unavailable",
      simulation_not_ready: "unavailable",
      simulation_cap_reached: "unavailable",
      billing_not_rateable: "unavailable",
      diary_off: "unavailable",
      diary_mode_refused: "unavailable",
      diary_switch_refused: "unavailable",
      diary_paused: "unavailable",
      waitlist_off: "unavailable",
      waitlist_gone: "unavailable",
      time_taken: "unavailable",
      time_not_free: "unavailable",
      appointment_state: "unavailable",
      diary_draft_unchecked: "unavailable",
      no_phone: "unavailable",
      not_paused: "notPaused",
      window_closed: "windowClosed",
      already_paused: "alreadyPaused",
      chat_over: "chatOver",
      contact_blocked: "contactBlocked",
      forbidden_origin: "unavailable",
      unsupported_media_type: "unavailable",
      api_unreachable: "unavailable",
      upstream_error: "unavailable",
    });
  });
});

describe("the words for a refused send", () => {
  it("has an entry for every error code of the contract", () => {
    for (const code of errorCodes) expect(Object.hasOwn(REFUSAL_OF, code), code).toBe(true);
  });

  it.each([
    ["he", he],
    ["en", en],
  ])("%s has words for each kind", (_locale, catalogue) => {
    const words = catalogue.Playground.refusal as Record<string, string>;
    for (const kind of new Set(Object.values(REFUSAL_OF))) expect(words[kind], kind).toBeTruthy();
  });

  it("knows a code that is not in the table as unavailable, even one named like a prototype key", () => {
    expect(refusalOf("toString")).toBe("unavailable");
    expect(refusalOf(undefined)).toBe("unavailable");
    expect(refusalOf("conversation_full")).toBe("full");
  });

  it("knows the busy code the contract does not name yet, and says something general for a code from the future", () => {
    expect(refusalOf("receptionist_busy")).toBe("overloaded");
    expect(refusalOf("a_code_from_the_future")).toBe("unavailable");
  });
});

describe("whether the API may have stored the message", () => {
  it("is unclear for what the relay says when the call went out and nothing came back, and for no code at all", () => {
    for (const code of ["api_unreachable", "upstream_error", null])
      expect(isUnclear(code), String(code)).toBe(true);
  });

  it("is unclear when the API's database failed: the answer may already be running (T383)", () => {
    // A send starts its answer before the request's own session opens, so that 503 can come after the
    // message was stored. The same key then gets the stored turn, and a key that stored nothing sends.
    expect(isUnclear("database_unavailable")).toBe(true);
  });

  it("is clear for what the API itself said, and for what the relay refused before the call", () => {
    for (const code of [
      "conversation_full",
      "turn_in_progress",
      "receptionist_busy",
      "model_unavailable",
      "not_published",
      "unauthenticated",
      "not_found",
      "forbidden_origin",
      "bad_request",
      "payload_too_large",
      "from_the_future",
    ]) {
      expect(isUnclear(code), code).toBe(false);
    }
  });
});
