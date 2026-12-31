// The two routes of the card setup (T460): where the provider sends the browser back, and the demo test page's form.
import { describe, expect, it, vi } from "vitest";
import { safeNextPath } from "../auth/next-path";
import { AuthUnavailableError } from "../auth/session";
import { ID, OTHER_ID } from "../test-support/businesses";
import { cardReturn, isVisit, smallForm, testCardChoice } from "./card-return";
import { CARD_COOKIE, parseCardCookie } from "./card-setup";
import { GET, HEAD } from "../app/[locale]/auth/billing-card/route";
import { POST } from "../app/[locale]/auth/billing-card/test/route";

const SEALED = "0a1b2c3d.k1.SECRET-nonce.SECRET-sealed";
const SETUP = "7a7a7a7a-7a7a-4a7a-8a7a-7a7a7a7a7a7a";
const cookie = `he.${ID}.${SEALED}`;
const signedIn = async () => ({ claims: {}, accessToken: "tok" });
const ok = (value: object) => vi.fn(async () => ({ status: "ok", value }));

const seen = (response: Response) => ({
  status: response.status,
  location: response.headers.get("location") ?? "",
  cookie: response.headers.get("set-cookie"),
});

const back = async (
  held: string | undefined,
  finish: ReturnType<typeof vi.fn> = vi.fn(),
  session: () => Promise<unknown> = signedIn,
) => seen(await cardReturn("he", held, { finish: finish as never, session: session as never }));

const form = (outcome: string, business = ID) => new URLSearchParams({ business, outcome });
const demo = (adding = "test") => vi.fn(async () => ({ status: "ok", card: null, adding }));
const press = async (
  data: URLSearchParams | null,
  held: string | undefined = cookie,
  choose: ReturnType<typeof vi.fn> = vi.fn(),
  session: () => Promise<unknown> = signedIn,
  card: ReturnType<typeof vi.fn> = demo(),
) =>
  seen(
    await testCardChoice("he", async () => data, held, {
      choose: choose as never,
      session: session as never,
      card: card as never,
    }),
  );
const next = (location: string) => new URLSearchParams(location.split("?")[1]).get("next");
const params = { params: Promise.resolve({ locale: "he" }) };
const request = (headers: Record<string, string>, body?: string) =>
  new Request("http://127.0.0.1:3000/auth/billing-card", {
    method: body === undefined ? "GET" : "POST",
    headers: { host: "127.0.0.1:3000", ...headers },
    body,
  }) as never;

describe("the card cookie", () => {
  it("holds the language, the business and the sealed attempt, and nothing else passes", () => {
    expect(parseCardCookie(`en.${ID}.${SEALED}`)).toEqual({
      locale: "en",
      businessId: ID,
      attempt: SEALED,
    });
    for (const value of [undefined, "", `fr.${ID}.${SEALED}`, `he.x.${SEALED}`, `he.${ID}`]) {
      expect(parseCardCookie(value)).toBeNull();
    }
  });
});

describe("the return from the card page", () => {
  it("finishes with the cookie's attempt and lands on the notice, the attempt in no address", async () => {
    const finish = ok({ status: "saving", attemptId: SETUP });
    const out = await back(`en.${ID}.${SEALED}`, finish);
    expect(finish).toHaveBeenCalledExactlyOnceWith("tok", ID, SEALED);
    expect(out.status).toBe(303);
    expect(out.location).toBe(`/en/businesses/${ID}/billing?card=saving&setup=${SETUP}`);
    expect(out.cookie).toContain(`${CARD_COOKIE}=; Max-Age=0`);
  });

  it.each(["expired", "invalid"])("an attempt the API calls %s is told so", async (status) => {
    const out = await back(cookie, ok({ status }));
    expect(out.location).toBe(`/businesses/${ID}/billing?card=${status}`);
    expect(out.cookie).toContain("Max-Age=0");
  });

  it("with no attempt in this browser it asks the API nothing", async () => {
    const finish = vi.fn();
    const out = await back(undefined, finish);
    expect(out.location).toBe("/businesses");
    expect(finish).not.toHaveBeenCalled();
  });

  it("signed out goes to sign-in and back here, and finishes nothing yet", async () => {
    const finish = vi.fn();
    const out = await back(cookie, finish, async () => null);
    expect(out.location).toContain("/sign-in?next=");
    expect(next(out.location)).toBe("/auth/billing-card");
    // What sign-in will accept as the way back.
    expect(safeNextPath(next(out.location))).toBe("/auth/billing-card");
    expect(finish).not.toHaveBeenCalled();
    expect(out.cookie).toBeNull();
  });

  it("with Auth or the API down it says there was no answer and keeps the attempt", async () => {
    const down = await back(cookie, vi.fn(), async () => {
      throw new AuthUnavailableError();
    });
    const failed = await back(
      cookie,
      vi.fn(async () => ({ status: "unavailable" })),
    );
    for (const out of [down, failed]) {
      expect(out.location).toBe(`/businesses/${ID}/billing?card=unanswered`);
      expect(out.cookie).toBeNull();
    }
  });

  it("a member who may no longer do it lands on billing with no notice", async () => {
    const out = await back(
      cookie,
      vi.fn(async () => ({ status: "forbidden" })),
    );
    expect(out.location).toBe(`/businesses/${ID}/billing`);
    expect(out.cookie).toContain("Max-Age=0");
  });

  it("a HEAD spends nothing", async () => {
    expect((await HEAD()).status).toBe(405);
  });

  it.each<Record<string, string>>([
    { rsc: "1" },
    { "next-router-prefetch": "1" },
    { purpose: "prefetch" },
    { "sec-purpose": "prefetch;prerender" },
    { "sec-fetch-mode": "cors" },
  ])("only a visit finishes: %j does nothing", async (headers) => {
    expect(isVisit(new Headers(headers))).toBe(false);
    // Before the cookie is read (reading it here would throw).
    const out = await GET(request(headers), params);
    expect(out.status).toBe(204);
    expect(out.headers.get("set-cookie")).toBeNull();
  });

  it("a navigation is a visit, also from a browser that names no mode", () => {
    expect(isVisit(new Headers({ "sec-fetch-mode": "navigate" }))).toBe(true);
    expect(isVisit(new Headers())).toBe(true);
  });
});

describe("the test page's form", () => {
  it("seals the choice into the cookie and goes to the return address", async () => {
    const choose = ok({ status: "chosen", attempt: "0a1b2c3d.k1.next.sealed" });
    const out = await press(form("decline"), cookie, choose);
    expect(choose).toHaveBeenCalledExactlyOnceWith("tok", ID, SEALED, "decline");
    expect(out.location).toBe("/auth/billing-card");
    expect(out.cookie).toContain(`${CARD_COOKIE}=he.${ID}.0a1b2c3d.k1.next.sealed;`);
    expect(out.cookie).toContain("HttpOnly; SameSite=Lax");
  });

  it("cancel chooses nothing and drops the attempt", async () => {
    const choose = vi.fn();
    const out = await press(form("cancel"), cookie, choose);
    expect(out.location).toBe(`/businesses/${ID}/billing?card=cancelled`);
    expect(out.cookie).toContain("Max-Age=0");
    expect(choose).not.toHaveBeenCalled();
  });

  it("with no open request for this business it says so, not that time passed", async () => {
    const choose = vi.fn();
    for (const held of ["", `he.${OTHER_ID}.${SEALED}`]) {
      const out = await press(form("approve"), held, choose);
      expect(out.location).toBe(`/businesses/${ID}/billing?card=closed`);
      expect(out.cookie).toBeNull();
    }
    expect(choose).not.toHaveBeenCalled();
  });

  it("a made-up outcome or business chooses nothing", async () => {
    const choose = vi.fn();
    const odd = await press(form("free-money"), cookie, choose);
    expect(odd.location).toBe(`/businesses/${ID}/billing?card=invalid`);
    expect((await press(form("approve", "x"), cookie, choose)).location).toBe("/businesses");
    expect(choose).not.toHaveBeenCalled();
  });

  it("is not there unless the API says the demo is on", async () => {
    const choose = vi.fn();
    for (const adding of ["provider", "unavailable"]) {
      const out = await press(form("approve"), cookie, choose, signedIn, demo(adding));
      expect(out.status).toBe(404);
      expect(out.cookie).toBeNull();
    }
    expect(choose).not.toHaveBeenCalled();
  });

  it("a body that is no small form is refused", async () => {
    const choose = vi.fn();
    expect((await press(null, cookie, choose)).status).toBe(400);
    expect(choose).not.toHaveBeenCalled();
  });

  it("signed out chooses nothing, reads no body and leads back to the test page", async () => {
    const choose = vi.fn();
    const read = vi.fn();
    const out = await testCardChoice("he", read, cookie, {
      choose: choose as never,
      session: async () => null,
    });
    expect(next(seen(out).location)).toBe(`/businesses/${ID}/billing/test-card`);
    expect(out.headers.get("set-cookie")).toBeNull();
    expect(read).not.toHaveBeenCalled();
    expect(choose).not.toHaveBeenCalled();
  });

  it.each<Record<string, string>>([{}, { origin: "https://evil.example" }, { origin: "null" }])(
    "a post that is not from this site (%j) is refused before anything is read",
    async (headers) => {
      const posted = request(headers, "outcome=approve");
      const out = await POST(posted, params);
      expect(out.status).toBe(403);
      expect((posted as Request).bodyUsed).toBe(false);
    },
  );

  it("reads a form of a few fields and nothing larger or of another kind", async () => {
    const type = { "content-type": "application/x-www-form-urlencoded" };
    const ok = await smallForm(request(type, "outcome=approve&business=b"));
    expect(ok?.get("outcome")).toBe("approve");
    expect(await smallForm(request(type, `outcome=${"a".repeat(3000)}`))).toBeNull();
    expect(await smallForm(request({ "content-type": "multipart/form-data" }, "x"))).toBeNull();
    expect(await smallForm(request({ "content-type": "application/json" }, "{}"))).toBeNull();
  });
});
