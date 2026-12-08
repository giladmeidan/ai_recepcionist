import { beforeEach, describe, expect, it, vi } from "vitest";

const calls = vi.hoisted(() => ({
  inter: vi.fn(),
  heebo: vi.fn(),
  mono: vi.fn(),
}));

vi.mock("next/font/google", () => {
  const make =
    (spy: (options: unknown) => void, family: string) => (options: { variable: string }) => {
      spy(options);
      return { className: family, variable: `v${options.variable}` };
    };
  return {
    Inter: make(calls.inter, "inter"),
    Heebo: make(calls.heebo, "heebo"),
    IBM_Plex_Mono: make(calls.mono, "mono"),
  };
});

describe("fonts", () => {
  beforeEach(() => vi.resetModules());

  it("loads Inter for Latin at 400, 500, 600 and 700, with no fallback face", async () => {
    await import("./fonts");
    expect(calls.inter).toHaveBeenCalledTimes(1);
    // No "Inter Fallback" (a local Arial, which has Hebrew letters): a Hebrew letter must pass
    // over Inter to Heebo, the next family in --font-sans. Webpack needs `adjustFontFallback: false`
    // for that, Turbopack an explicit `fallback`.
    expect(calls.inter).toHaveBeenCalledWith({
      subsets: ["latin"],
      weight: ["400", "500", "600", "700"],
      display: "swap",
      fallback: [],
      adjustFontFallback: false,
      variable: "--font-inter",
    });
  });

  it("loads Heebo for Hebrew (and Latin) at 400, 500, 600 and 700", async () => {
    await import("./fonts");
    expect(calls.heebo).toHaveBeenCalledTimes(1);
    expect(calls.heebo).toHaveBeenCalledWith({
      subsets: ["hebrew", "latin"],
      weight: ["400", "500", "600", "700"],
      display: "swap",
      variable: "--font-heebo",
    });
  });

  it("keeps IBM Plex Mono for technical details, at 400 and 500", async () => {
    await import("./fonts");
    expect(calls.mono).toHaveBeenCalledTimes(1);
    expect(calls.mono).toHaveBeenCalledWith({
      subsets: ["latin"],
      weight: ["400", "500"],
      display: "swap",
      variable: "--font-plex-mono",
    });
  });

  it("gives <html> the three variable classes", async () => {
    const { fontVariables } = await import("./fonts");
    expect(fontVariables.split(" ")).toEqual([
      "v--font-inter",
      "v--font-heebo",
      "v--font-plex-mono",
    ]);
  });
});
