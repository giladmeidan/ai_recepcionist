import { describe, expect, it } from "vitest";
import { detailLink } from "./detail-link";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const SERVICE = "22222222-2222-4222-8222-222222222221";
const at = `/businesses/${ID}`;

describe("detailLink", () => {
  it.each([
    [`service.${SERVICE}`, "service", `${at}/details/services/${SERVICE}`],
    [`booking_free.${SERVICE}`, "service", `${at}/details/services/${SERVICE}`],
    ["booking_free", "hours", `${at}/details/hours`],
    ["booking_free.sunday", "hours", `${at}/details/hours`],
    ["booking_busy", "hours", `${at}/details/hours`],
    ["out_of_policy.2027-03-07", "hours", `${at}/details/hours`],
    [`policy.${SERVICE}`, "policies", `${at}/details/policies`],
    ["handoff.complaint", "rules", `${at}/receptionist#receptionist-rules`],
    ["booking_off", "permissions", `${at}/receptionist#receptionist-permissions`],
    ["unknown", "faqs", `${at}/details/faqs`],
    ["language_switch", "speech", `${at}/receptionist`],
  ])("%s is about %s", (key, about, href) => {
    expect(detailLink(ID, key, true)).toEqual({ about, href });
  });

  it("links the list of an older draft, whose entry may be gone, and nothing for a key it does not know", () => {
    expect(detailLink(ID, `service.${SERVICE}`, false)?.href).toBe(`${at}/details/services`);
    expect(detailLink(ID, "service.../../x", true)?.href).toBe(`${at}/details/services`);
    expect(detailLink(ID, "gift.1", true)).toBeNull();
  });
});
