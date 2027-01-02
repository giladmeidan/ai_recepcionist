// The page of the switch of diaries (T354): who gets its controls. What it shows has tests of its own.
import { beforeEach, expect, it, vi } from "vitest";
import { catalogues, esc, html, ID, view } from "../../../../../../test-support/businesses";

const load = vi.hoisted(() => ({
  businessParams: vi.fn(async (params: Promise<unknown>) => params),
  loadBusiness: vi.fn(),
  loadDiaryMode: vi.fn(),
}));
vi.mock("../../../../../../business/load", () => load);
const screen = vi.hoisted(() => vi.fn());
vi.mock("../../../../../../components/diary-switch-screen", () => ({
  DiarySwitchScreen: (props: unknown) => {
    screen(props);
    return <main>the screen</main>;
  },
}));
vi.mock("next-intl/server", () => ({
  getTranslations:
    async ({ locale }: { locale: "he" | "en" }) =>
    (key: string) =>
      key
        .split(".")
        .reduce<unknown>(
          (at, name) => (at as Record<string, unknown>)[name],
          catalogues[locale].Diary,
        ),
}));

import DiarySwitchPage from "./page";

const draw = async () =>
  html("he", await DiarySwitchPage({ params: Promise.resolve({ locale: "he", id: ID }) }));
const m = catalogues.he.Diary.switch;

beforeEach(() => {
  screen.mockReset();
  load.loadDiaryMode.mockResolvedValue("own");
});

it.each(["owner", "administrator"])("gives the switch to the %s", async (role) => {
  load.loadBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
  expect(await draw()).toContain("the screen");
  expect(screen).toHaveBeenCalledWith(
    expect.objectContaining({ businessId: ID, mode: "own", timeZone: "Asia/Jerusalem" }),
  );
});

it.each(["operator", "viewer"])("tells the %s who may switch, with no control", async (role) => {
  load.loadBusiness.mockResolvedValue({ status: "ok", business: view({ role }) });
  const out = await draw();
  expect(out).toContain(esc(m.readOnly));
  expect(out).not.toMatch(/<button|<a /);
  expect(screen).not.toHaveBeenCalled();
});

it("says that it could not load, with a retry", async () => {
  load.loadBusiness.mockResolvedValue({ status: "error" });
  const out = await draw();
  expect(out).toContain(esc(m.problems.load));
  expect(out).toContain(`/businesses/${ID}/diary/switch`);
});
