import { execFileSync } from "node:child_process";
import path from "node:path";
import { expect, type Page } from "@playwright/test";
import { accessToken } from "./api";

// What one source says about one thing, as `proposals.suggest.Suggestion` takes it.
export type SuggestedFact = {
  kind: "location" | "hours" | "service" | "employee" | "policy" | "faq" | "preferences";
  fields: Record<string, unknown>;
  source: "website" | "file" | "interview";
  source_name?: string;
  source_place?: string;
  quote?: string;
  source_date?: string;
  source_date_kind?: "document" | "read";
  confidence?: "high" | "check";
};

// Suggests `facts` for the business as the person signed in in `page` (`suggest_facts.py`).
export async function suggestFacts(
  page: Page,
  businessId: string,
  facts: SuggestedFact[],
): Promise<void> {
  const asked = { token: await accessToken(page), business_id: businessId, suggestions: facts };
  const command = ["run", "--locked", "--all-packages", "python"];
  const added = execFileSync("uv", [...command, "tests/e2e/support/suggest_facts.py"], {
    cwd: path.resolve(__dirname, "../../.."),
    input: JSON.stringify(asked),
    encoding: "utf8",
    timeout: 60_000,
  });
  expect(Number(added), "suggestions added").toBe(facts.length);
}
