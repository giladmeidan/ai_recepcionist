import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { checkWhatsapp, connectWhatsapp, disconnectWhatsapp, readWhatsapp } from "./whatsapp";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const META_TOKEN = "EAAB-SECRET-META-TOKEN";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}/channels/whatsapp`;

const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const logged = () =>
  vi
    .mocked(console.error)
    .mock.calls.map((call) => call.join(" "))
    .join("\n");

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const NUMBER = {
  id: "7a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
  status: "connected",
  phone_number_id: "104000000000001",
  display_phone_number: "972501234567",
  verified_name: "מספרת דנה",
  last_checked_at: "2026-12-17T09:00:00Z",
  last_check_code: "ok",
};

describe("readWhatsapp", () => {
  it("gives the card, or no number", async () => {
    const fetcher = answering(200, { configured: true, whatsapp: NUMBER, simulator: false });
    expect(await readWhatsapp(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      view: { configured: true, whatsapp: NUMBER, simulator: false },
    });
    expect(fetcher.mock.calls[0]![0]).toBe(BASE);
    const none = answering(200, { configured: false, whatsapp: null, simulator: true });
    expect(await readWhatsapp(TOKEN, ID, options(none))).toEqual({
      status: "ok",
      view: { configured: false, whatsapp: null, simulator: true },
    });
  });

  it("never shows the simulator's connection as the salon's number", async () => {
    const body = {
      configured: true,
      whatsapp: { ...NUMBER, phone_number_id: `sim.${ID}` },
      simulator: true,
    };
    expect(await readWhatsapp(TOKEN, ID, options(answering(200, body)))).toEqual({
      status: "ok",
      view: { configured: true, whatsapp: null, simulator: true },
    });
  });

  it.each([
    ["no configured", { whatsapp: null }],
    ["an unknown status", { configured: true, whatsapp: { ...NUMBER, status: "odd" } }],
    ["no number id", { configured: true, whatsapp: { ...NUMBER, phone_number_id: 1 } }],
  ])("is an error for a body with %s", async (_name, body) => {
    expect(await readWhatsapp(TOKEN, ID, options(answering(200, body)))).toEqual({
      status: "error",
    });
  });
});

describe("connectWhatsapp", () => {
  const number = { phoneNumberId: "104000000000001", token: META_TOKEN };

  it("sends the number and the token once and gives the outcome, never the token", async () => {
    const fetcher = answering(200, { outcome: "connected", whatsapp: NUMBER });
    const result = await connectWhatsapp(TOKEN, ID, number, options(fetcher));
    expect(result).toEqual({ status: "ok", outcome: "connected" });
    expect(JSON.stringify(result)).not.toContain(META_TOKEN);
    const [called, init] = fetcher.mock.calls[0]!;
    expect(called).toBe(`${BASE}/connect`);
    expect(JSON.parse(init.body as string)).toEqual({
      phone_number_id: "104000000000001",
      access_token: META_TOKEN,
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("gives a refusal as an outcome, and logs no token on a failure", async () => {
    const refused = answering(200, { outcome: "token_refused", whatsapp: null });
    expect(await connectWhatsapp(TOKEN, ID, number, options(refused))).toEqual({
      status: "ok",
      outcome: "token_refused",
    });
    expect(await connectWhatsapp(TOKEN, ID, number, options(answering(500, {})))).toEqual({
      status: "error",
    });
    expect(logged()).not.toContain(META_TOKEN);
  });

  it.each([
    [403, "forbidden"],
    [404, "not_found"],
    [422, "invalid"],
    [503, "unavailable"],
  ])("maps %i to %s", async (status, expected) => {
    const result = await connectWhatsapp(TOKEN, ID, number, options(answering(status, {})));
    expect(result.status).toBe(expected);
  });

  it("is an error for an outcome it does not know", async () => {
    const odd = answering(200, { outcome: "odd", whatsapp: null });
    expect(await connectWhatsapp(TOKEN, ID, number, options(odd))).toEqual({ status: "error" });
  });
});

describe("checkWhatsapp and disconnectWhatsapp", () => {
  it("gives the code of a check", async () => {
    const fetcher = answering(200, { code: "unreadable", whatsapp: NUMBER });
    expect(await checkWhatsapp(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      code: "unreadable",
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/check`);
    const odd = answering(200, { code: "odd" });
    expect(await checkWhatsapp(TOKEN, ID, options(odd))).toEqual({ status: "error" });
    expect((await checkWhatsapp(TOKEN, ID, options(answering(404, {})))).status).toBe("not_found");
  });

  it("disconnects with a DELETE that answers 204", async () => {
    const fetcher = answering(204);
    expect(await disconnectWhatsapp(TOKEN, ID, options(fetcher))).toEqual({ status: "ok" });
    const [called, init] = fetcher.mock.calls[0]!;
    expect([called, init.method]).toEqual([BASE, "DELETE"]);
    expect((await disconnectWhatsapp(TOKEN, ID, options(answering(403, {})))).status).toBe(
      "forbidden",
    );
  });
});
