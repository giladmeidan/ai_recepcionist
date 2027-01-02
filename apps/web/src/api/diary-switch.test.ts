// The client of the switch of diaries (T354): where each call goes, and that each answer and each refusal keeps its
// meaning. An answer that cannot be read after a press is never "it failed": what it did is not known.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  copyBack,
  finishBack,
  leaveOwn,
  pressSwitch,
  readBack,
  readSwitchList,
  startBack,
  stayOnOwn,
  type SwitchPress,
} from "./diary-switch";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const ROW = "11111111-1111-4111-8111-111111111111";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}/diary/switch`;

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
const answering = (status: number, body: unknown) =>
  vi.fn<Fetch>(async () => Response.json(body, { status }));
const options = (fetcher: unknown) => ({
  fetch: fetcher as typeof fetch,
  env: { API_BASE_URL: "http://127.0.0.1:8046" },
});
const logged = () => vi.mocked(console.error).mock.calls.flat().join("\n");

const LIST = {
  fingerprint: "a".repeat(64),
  seen_at: "2027-01-05T08:00:00Z",
  ...Object.fromEntries(
    ["appointments", "events", "removed", "cancelled_here", "gone", "not_read"].map((name) => [
      name,
      [],
    ]),
  ),
};
const VIEW = {
  total: 2,
  copied: 1,
  conflicts: [],
  removals: [],
  time_off: 0,
  can_leave: false,
};
const FINISH = { choices: [], removals: ["event"] };
const STEP = { after: null, total: 2, copied: 2, failed: [], conflicts: [] };
const STAY = { left: [], edited: [], unknown: [] };
const PRESS = { fingerprint: LIST.fingerprint } as unknown as SwitchPress;

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const CALLS = [
  ["GET", "", LIST, (o: object) => readSwitchList(TOKEN, ID, o), { value: LIST }],
  [
    "POST",
    "",
    { outcome: "switched" },
    (o: object) => pressSwitch(TOKEN, ID, PRESS, o),
    { changed: null },
  ],
  [
    "POST",
    "",
    { outcome: "changed", seen: LIST },
    (o: object) => pressSwitch(TOKEN, ID, PRESS, o),
    { changed: LIST },
  ],
  ["GET", "/back", VIEW, (o: object) => readBack(TOKEN, ID, o), { value: VIEW }],
  ["POST", "/back/start", VIEW, (o: object) => startBack(TOKEN, ID, o), { value: VIEW }],
  [
    "POST",
    "/back/copy",
    STEP,
    (o: object) => copyBack(TOKEN, ID, { after: ROW, choices: [] }, o),
    { value: STEP },
  ],
  [
    "POST",
    "/back/finish",
    { outcome: "switched" },
    (o: object) => finishBack(TOKEN, ID, FINISH, o),
    { incomplete: null },
  ],
  [
    "POST",
    "/back/finish",
    { outcome: "incomplete", view: VIEW },
    (o: object) => finishBack(TOKEN, ID, FINISH, o),
    { incomplete: VIEW },
  ],
  ["POST", "/back/stay", STAY, (o: object) => stayOnOwn(TOKEN, ID, o), { value: STAY }],
  [
    "POST",
    "/back/leave",
    { mode: "google" },
    (o: object) => leaveOwn(TOKEN, ID, o),
    { value: true },
  ],
] as const;

it.each(CALLS)("%s %s gives what the API answered", async (method, path, body, run, expected) => {
  const fetcher = answering(200, body);
  expect(await run(options(fetcher))).toEqual({ status: "ok", ...expected });
  expect(fetcher.mock.calls[0]).toMatchObject([`${BASE}${path}`, { method }]);
});

it("leaving without Google sends the owner's own yes", async () => {
  const fetcher = answering(200, { mode: "google" });
  await leaveOwn(TOKEN, ID, options(fetcher));
  expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({ confirmed: true });
});

it("the change names the removals the owner was shown", async () => {
  const fetcher = answering(200, { outcome: "switched" });
  await finishBack(TOKEN, ID, FINISH, options(fetcher));
  expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual(FINISH);
});

it.each(CALLS)(
  "%s %s: a 200 nobody can read is unknown after a press",
  async (method, _p, _b, run) => {
    expect(await run(options(answering(200, { odd: "דנה" })))).toEqual({
      status: method === "GET" ? "error" : "unavailable",
    });
    expect(logged()).not.toContain("דנה");
    expect(logged()).not.toContain("SECRET");
  },
);

describe("a refusal", () => {
  const refused = (code: string, details: unknown[] | null) => ({
    error: { code, message: "x", details },
  });
  const about = (type: string, ...ids: string[]) =>
    ids.map((id) => ({ loc: ["body", "appointments", id], type, msg: "x" }));

  it.each([
    [
      409,
      refused("diary_switch_refused", about("same_hour", ROW, ID)),
      { status: "refused", reason: "same_hour", ids: [ROW, ID] },
    ],
    [
      409,
      refused("diary_switch_refused", [{ loc: ["body"], type: "no_team", msg: "x" }]),
      { status: "refused", reason: "no_team", ids: [] },
    ],
    [409, refused("diary_switch_refused", about("news", ROW)), { status: "error" }],
    [
      409,
      refused("diary_draft_unchecked", [
        { loc: ["draft", "items", "cancel"], type: "x", msg: "x" },
      ]),
      { status: "unchecked", items: ["cancel"] },
    ],
    [409, refused("diary_mode_refused", null), { status: "mode_refused" }],
    [403, refused("forbidden", null), { status: "forbidden" }],
    [404, refused("not_found", null), { status: "not_found" }],
    [429, refused("rate_limited", null), { status: "too_many" }],
    [401, refused("unauthenticated", null), { status: "unauthenticated" }],
  ])("%i %j", async (status, body, expected) => {
    expect(await pressSwitch(TOKEN, ID, PRESS, options(answering(status, body)))).toEqual(expected);
  });

  it("is unknown when there is no answer", async () => {
    const fetcher = vi.fn<Fetch>().mockRejectedValue(new TypeError("fetch failed"));
    expect(await startBack(TOKEN, ID, options(fetcher))).toEqual({ status: "unavailable" });
  });
});
