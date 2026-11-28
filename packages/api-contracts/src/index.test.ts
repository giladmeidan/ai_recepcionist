import { describe, expectTypeOf, it } from "vitest";

import type { components, operations, paths } from "./index";

// Vitest does not check types when it runs. `tsc --noEmit` does, because this file is in the
// package's tsconfig `include` (`make typecheck`); the runtime body only has to not throw.
type HealthOk = paths["/health"]["get"]["responses"]["200"]["content"]["application/json"];

type HealthResponses = operations["health"]["responses"];

describe("generated API types", () => {
  it("types the /health 200 body as the HealthResponse schema", () => {
    expectTypeOf<HealthOk["status"]>().toEqualTypeOf<"ok">();
    expectTypeOf<HealthOk["status"]>().toEqualTypeOf<
      components["schemas"]["HealthResponse"]["status"]
    >();
  });

  it("types every error body of /health as the ErrorEnvelope schema", () => {
    expectTypeOf<HealthResponses["default"]["content"]["application/json"]>().toEqualTypeOf<
      components["schemas"]["ErrorEnvelope"]
    >();
    expectTypeOf<HealthResponses["503"]["content"]["application/json"]>().toEqualTypeOf<
      components["schemas"]["ErrorEnvelope"]
    >();
  });

  it("types the error code as the ErrorCode schema", () => {
    expectTypeOf<components["schemas"]["ErrorEnvelope"]["error"]["code"]>().toEqualTypeOf<
      components["schemas"]["ErrorCode"]
    >();
  });

  it("keys operations by handler name, not by the generated default", () => {
    // @ts-expect-error "health_health_get" is not a key of `operations`
    type Old = operations["health_health_get"];
    expectTypeOf<Old>().toBeAny();
  });

  it("has no type for a path the API does not serve", () => {
    // @ts-expect-error "/nope" is not a key of `paths`
    type Missing = paths["/nope"];
    expectTypeOf<Missing>().toBeAny();
  });
});
