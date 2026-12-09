// The focus after the agent's suggestion and after a decision on it (T211, criterion 12). Like code-focus.test.tsx, the
// effects do not run in `renderToStaticMarkup` and there is no DOM: `useRef` hands out elements with a `focus` spy,
// `useEffect` only collects the effects, and the test runs them as React does after the mount, which is the first run
// (and never focuses on an idle state), and after an answer, which is the second.
import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import he from "../../messages/he.json";
import { ID } from "../test-support/businesses";

const dom = vi.hoisted(() => ({
  effects: [] as (() => void)[],
  // Which message got the focus, in the order the page draws them: the button's answer, then the decision's.
  focused: [] as string[],
  refs: 0,
  asked: { status: "idle" } as unknown,
  decided: { status: "idle" } as unknown,
  calls: 0,
}));

vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useEffect: (effect: () => void) => void dom.effects.push(effect),
  useRef: () => {
    const name = dom.refs++ % 2 === 0 ? "asked" : "decided";
    return { current: { focus: () => dom.focused.push(name) } };
  },
  // The component asks for the button's state first and the decision's second.
  useActionState: () => [dom.calls++ % 2 === 0 ? dom.asked : dom.decided, "ACTION"],
}));
vi.mock("../business/preferences-actions", () => ({
  suggestPreferencesAction: vi.fn(),
  decideFieldsAction: vi.fn(),
}));

import { ReceptionistSuggestions } from "./receptionist-suggestions";

function afterAnswer(asked: object, decided: object) {
  dom.asked = { status: "idle", ...asked };
  dom.decided = { status: "idle", ...decided };
  dom.effects.length = 0;
  dom.focused.length = 0;
  dom.refs = 0;
  dom.calls = 0;
  const html = renderToStaticMarkup(
    <NextIntlClientProvider locale="he" messages={he} timeZone="Asia/Jerusalem">
      <ReceptionistSuggestions
        businessId={ID}
        edits
        open={[]}
        approved={false}
        reviewFailed={false}
      />
    </NextIntlClientProvider>,
  );
  for (const effect of dom.effects) effect();
  return html;
}

beforeEach(() => vi.clearAllMocks());

describe("the focus lands on the outcome", () => {
  it("nothing is said, so nothing gets the focus", () => {
    afterAnswer({}, {});
    expect(dom.focused).toEqual([]);
  });

  it.each([
    [{ status: "done", reason: "suggested" }, he.Receptionist.suggest.done.suggested],
    [{ status: "done", reason: "all_set" }, he.Receptionist.suggest.done.all_set],
    [{ status: "failed", problem: "model_failed" }, he.Receptionist.suggest.problems.model_failed],
    [
      { status: "failed", problem: "model_unavailable" },
      he.Receptionist.suggest.problems.model_unavailable,
    ],
    [{ status: "failed", problem: "invalid" }, he.Receptionist.suggest.problems.invalid],
  ])("the button's answer %j is said in the message that gets it", (asked, words) => {
    const out = afterAnswer(asked, {});
    expect(out).toContain(words);
    expect(dom.focused).toEqual(["asked"]);
  });

  it.each([
    [{ status: "approved" }, he.Receptionist.suggestion.approved],
    [{ status: "partly" }, he.Receptionist.suggestion.partly],
    [{ status: "rejected" }, he.Receptionist.suggestion.rejected],
    [{ status: "kept", problem: "unavailable" }, he.Suggestions.problems.unavailable],
  ])("a decision's answer %j is said in the message that gets it", (decided, words) => {
    const out = afterAnswer({}, decided);
    expect(out).toContain(words);
    expect(dom.focused).toEqual(["decided"]);
  });
});

describe("a save that found fields with no choice", () => {
  it("names them in the message, and leaves the focus to the first of those rows", () => {
    const out = afterAnswer(
      {},
      { status: "kept", problem: "unchosen", fields: ["tone", "greeting"], proposal: ID },
    );
    const { tone, greeting } = he.Receptionist.fields;
    expect(out).toContain(
      he.Receptionist.suggestion.problems.unchosen.replace("{fields}", `${tone} ו${greeting}`),
    );
    // The message is a live region that still says it, but it does not take the focus from the row.
    expect(dom.focused).toEqual([]);
  });
});
