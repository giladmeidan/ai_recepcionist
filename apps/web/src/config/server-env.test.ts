import { beforeEach, describe, expect, it, vi } from "vitest";
import { getApiBaseUrl, getSupabaseConfig, resetServerEnvLog } from "./server-env";

const KEY = "sb_publishable_testvalue";

beforeEach(() => {
  resetServerEnvLog();
  vi.restoreAllMocks();
});

describe("getSupabaseConfig", () => {
  it("returns the URL (an origin) and the publishable key", () => {
    expect(
      getSupabaseConfig({ SUPABASE_URL: "http://127.0.0.1:54321", SUPABASE_PUBLISHABLE_KEY: KEY }),
    ).toEqual({
      url: "http://127.0.0.1:54321",
      publishableKey: KEY,
    });
  });

  it("returns null and names the variable, once, when SUPABASE_URL is missing", () => {
    const warn = vi.spyOn(console, "error").mockImplementation(() => {});
    const env = { SUPABASE_PUBLISHABLE_KEY: KEY };
    expect(getSupabaseConfig(env)).toBeNull();
    expect(getSupabaseConfig(env)).toBeNull();
    expect(warn).toHaveBeenCalledTimes(1);
    expect(String(warn.mock.calls[0]?.[0])).toContain("SUPABASE_URL");
    expect(JSON.stringify(warn.mock.calls)).not.toContain(KEY);
  });

  it("returns null when the publishable key is missing", () => {
    const warn = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(getSupabaseConfig({ SUPABASE_URL: "http://127.0.0.1:54321" })).toBeNull();
    expect(String(warn.mock.calls[0]?.[0])).toContain("SUPABASE_PUBLISHABLE_KEY");
  });

  it.each(["http://x/path", "ftp://x", "not a url", "http://x?q=1", "http://u:p@x"])(
    "rejects %s as a URL and never prints it",
    (value) => {
      const warn = vi.spyOn(console, "error").mockImplementation(() => {});
      expect(getSupabaseConfig({ SUPABASE_URL: value, SUPABASE_PUBLISHABLE_KEY: KEY })).toBeNull();
      expect(String(warn.mock.calls[0]?.[0])).toContain("SUPABASE_URL");
      expect(JSON.stringify(warn.mock.calls)).not.toContain(value);
    },
  );
});

describe("getApiBaseUrl", () => {
  it("defaults to the documented API port when unset", () => {
    expect(getApiBaseUrl({})).toBe("http://127.0.0.1:8010");
  });

  it("returns the origin that is set", () => {
    expect(getApiBaseUrl({ API_BASE_URL: "http://127.0.0.1:8028" })).toBe("http://127.0.0.1:8028");
  });

  it.each(["http://x/path", "ftp://x", "nonsense"])("returns null for %s", (value) => {
    const warn = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(getApiBaseUrl({ API_BASE_URL: value })).toBeNull();
    expect(String(warn.mock.calls[0]?.[0])).toContain("API_BASE_URL");
    expect(JSON.stringify(warn.mock.calls)).not.toContain(value);
  });
});

describe("the once-per-process log", () => {
  // Next bundles the proxy and the pages separately, so each gets its own copy of the module. The
  // report set lives on `globalThis`: two copies of the module log a variable once between them. A
  // module-level set would log twice, and this test would fail.
  it("is shared by two copies of the module", async () => {
    const warn = vi.spyOn(console, "error").mockImplementation(() => {});
    resetServerEnvLog();
    vi.resetModules();
    const first = await import("./server-env");
    vi.resetModules();
    const second = await import("./server-env");
    expect(second).not.toBe(first);
    expect(first.getSupabaseConfig({})).toBeNull();
    expect(second.getSupabaseConfig({})).toBeNull();
    const names = warn.mock.calls
      .map((call) => String(call[0]))
      .filter((m) => m.includes("SUPABASE_URL"));
    expect(names).toHaveLength(1);
  });
});
