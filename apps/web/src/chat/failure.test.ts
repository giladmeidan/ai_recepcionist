import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import { FAILURE_WORDS, failureWords, REFUSAL_OF, refusalOf } from "./failure";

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
