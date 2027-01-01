// The browser's side of the AI's suggestion (T373): what the route's answers come to on the page.
import { describe, expect, it, vi } from "vitest";
import { askGiftSuggestion } from "./diary-gift-suggest";

const answers = (response: Response) => vi.fn().mockResolvedValue(response);

describe("askGiftSuggestion", () => {
  it("posts once and answers the suggestion, or null", async () => {
    for (const suggestion of [{ visits: 4, gift: "y", reason: "z" }, null]) {
      const fetcher = answers(Response.json({ suggestion }));
      expect(await askGiftSuggestion("/the/route", fetcher)).toEqual({
        status: "suggested",
        suggestion,
      });
      expect(fetcher).toHaveBeenCalledTimes(1);
      expect(fetcher).toHaveBeenCalledWith("/the/route", { method: "POST" });
    }
  });

  it.each([
    [401, "signed_out"],
    [403, "forbidden"],
    [404, "gone"],
    [409, "diary_off"],
    [429, "too_many"],
    [503, "unavailable"],
    [502, "error"],
  ])("reads %i as %s", async (status, said) => {
    const fetcher = answers(Response.json({ error: { code: "x" } }, { status }));
    expect(await askGiftSuggestion("/r", fetcher)).toEqual({ status: said });
  });

  it("says unavailable with no network, and error for an answer it cannot read", async () => {
    const offline = vi.fn().mockRejectedValue(new TypeError("offline"));
    expect(await askGiftSuggestion("/r", offline)).toEqual({ status: "unavailable" });
    for (const body of ["<html>", "{}", '{"suggestion":5}']) {
      expect(await askGiftSuggestion("/r", answers(new Response(body)))).toEqual({
        status: "error",
      });
    }
  });
});
