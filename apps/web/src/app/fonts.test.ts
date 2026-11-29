import { beforeEach, describe, expect, it, vi } from "vitest";

const calls = vi.hoisted(() => ({
  hebrew: vi.fn(),
  sans: vi.fn(),
  mono: vi.fn(),
}));

vi.mock("next/font/google", () => {
  const make =
    (spy: (options: unknown) => void, family: string) => (options: { variable: string }) => {
      spy(options);
      return { className: family, variable: `v${options.variable}` };
    };
  return {
    IBM_Plex_Sans_Hebrew: make(calls.hebrew, "hebrew"),
    IBM_Plex_Sans: make(calls.sans, "sans"),
    IBM_Plex_Mono: make(calls.mono, "mono"),
  };
});

describe("fonts", () => {
  beforeEach(() => vi.resetModules());

  it.each([
    ["IBM Plex Sans Hebrew", "hebrew", ["hebrew", "latin"], "--font-plex-sans-hebrew"],
    ["IBM Plex Sans", "sans", ["latin"], "--font-plex-sans"],
    ["IBM Plex Mono", "mono", ["latin"], "--font-plex-mono"],
  ] as const)(
    "loads %s at weights 400 and 500 only, with a variable",
    async (_name, key, subsets, variable) => {
      await import("./fonts");
      expect(calls[key]).toHaveBeenCalledTimes(1);
      expect(calls[key]).toHaveBeenCalledWith({
        subsets,
        weight: ["400", "500"],
        display: "swap",
        variable,
      });
    },
  );

  it("gives <html> the three variable classes", async () => {
    const { fontVariables } = await import("./fonts");
    expect(fontVariables.split(" ")).toEqual([
      "v--font-plex-sans-hebrew",
      "v--font-plex-sans",
      "v--font-plex-mono",
    ]);
  });
});
