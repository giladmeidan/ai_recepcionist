import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Next telemetry is off by owner decision (T004, AC 21). Every `next ...` command in a package.json
// script must start with NEXT_TELEMETRY_DISABLED=1, e.g. "NEXT_TELEMETRY_DISABLED=1 next build".
function scriptsMissingTelemetryOff(scripts: Record<string, string>): string[] {
  return Object.entries(scripts).flatMap(([name, script]) =>
    script
      .split(/&&|\|\||;|\|/)
      .map((command) => command.trim())
      .filter((command) => /(^|\s)next(\s|$)/.test(command))
      .filter(
        (command) =>
          !/^(\w+=\S*\s+)*NEXT_TELEMETRY_DISABLED=1\s+(\w+=\S*\s+)*next(\s|$)/.test(command),
      )
      .map((command) => `script "${name}" runs "${command}" without NEXT_TELEMETRY_DISABLED=1`),
  );
}

describe("Next telemetry", () => {
  it("is switched off in every package.json script that runs next", () => {
    const manifest = JSON.parse(readFileSync(join(import.meta.dirname, "../package.json"), "utf8"));
    expect(Object.keys(manifest.scripts)).toEqual(
      expect.arrayContaining(["dev", "build", "start", "typecheck"]),
    );
    expect(scriptsMissingTelemetryOff(manifest.scripts)).toEqual([]);
  });

  it("notices a script that lost the setting, also after && and with other variables", () => {
    expect(scriptsMissingTelemetryOff({ build: "next build" })).toHaveLength(1);
    expect(
      scriptsMissingTelemetryOff({ a: "NEXT_TELEMETRY_DISABLED=1 next typegen && next lint" }),
    ).toHaveLength(1);
    expect(scriptsMissingTelemetryOff({ a: "NEXT_TELEMETRY_DISABLED=0 next dev" })).toHaveLength(1);
  });

  it("accepts the setting, with other variables around it, and ignores other commands", () => {
    expect(
      scriptsMissingTelemetryOff({
        a: "NEXT_TELEMETRY_DISABLED=1 next dev -H 127.0.0.1",
        b: "FOO=1 NEXT_TELEMETRY_DISABLED=1 BAR=2 next build",
        c: "NEXT_TELEMETRY_DISABLED=1 next typegen && NEXT_TELEMETRY_DISABLED=1 next build",
        d: "vitest run",
        e: "tsc --noEmit",
      }),
    ).toEqual([]);
  });
});
