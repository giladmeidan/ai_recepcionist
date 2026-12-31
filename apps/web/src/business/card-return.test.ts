// The two routes of the card setup (T460): where the provider sends the browser back, and the demo test page's form.
import { describe, expect, it, vi } from "vitest";
import { AuthUnavailableError } from "../auth/session";
import { ID, OTHER_ID } from "../test-support/businesses";
import { cardReturn, testCardChoice } from "./card-return";
import { CARD_COOKIE, parseCardCookie } from "./card-setup";
import { HEAD } from "../app/[locale]/auth/billing-card/route";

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

const form = (outcome: string, business = ID) => {
  const data = new FormData();
  data.set("business", business);
  data.set("outcome", outcome);
  return data;
};
const press = async (
  data: FormData,
  held: string | undefined = cookie,
  choose: ReturnType<typeof vi.fn> = vi.fn(),
  session: () => Promise<unknown> = signedIn,
) =>
  seen(
    await testCardChoice("he", data, held, {
      choose: choose as never,
      session: session as never,
    }),
  );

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

  it("signed out goes to sign-in and back to billing, and finishes nothing", async () => {
    const finish = vi.fn();
    const out = await back(cookie, finish, async () => null);
    expect(out.location).toContain("/sign-in?next=");
    expect(decodeURIComponent(out.location)).toContain(`/businesses/${ID}/billing`);
    expect(finish).not.toHaveBeenCalled();
    expect(out.cookie).toBeNull();
  });

  it("with Auth or the API down it says so and keeps the attempt", async () => {
    const down = await back(cookie, vi.fn(), async () => {
      throw new AuthUnavailableError();
    });
    const failed = await back(
      cookie,
      vi.fn(async () => ({ status: "unavailable" })),
    );
    for (const out of [down, failed]) {
      expect(out.location).toBe(`/businesses/${ID}/billing?card=unavailable`);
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

  it("with no attempt for this business, or a made-up outcome, chooses nothing", async () => {
    const choose = vi.fn();
    for (const held of [undefined, `he.${OTHER_ID}.${SEALED}`]) {
      const out = await press(form("approve"), held === undefined ? "" : held, choose);
      expect(out.location).toBe(`/businesses/${ID}/billing?card=expired`);
    }
    const odd = await press(form("free-money"), cookie, choose);
    expect(odd.location).toBe(`/businesses/${ID}/billing?card=invalid`);
    expect((await press(form("approve", "x"), cookie, choose)).location).toBe("/businesses");
    expect(choose).not.toHaveBeenCalled();
  });

  it("signed out chooses nothing", async () => {
    const choose = vi.fn();
    const out = await press(form("approve"), cookie, choose, async () => null);
    expect(out.location).toContain("/sign-in?next=");
    expect(choose).not.toHaveBeenCalled();
  });
});
