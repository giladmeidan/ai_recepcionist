import { describe, expect, it } from "vitest";
import { ID } from "../test-support/businesses";
import { detailsPath, receptionistPath } from "./sections";

describe("detailsPath", () => {
  it("is the first page, or a section of it", () => {
    expect(detailsPath(ID)).toBe(`/businesses/${ID}/details`);
    expect(detailsPath(ID, "hours")).toBe(`/businesses/${ID}/details/hours`);
  });

  // T211: every link to the preferences, and every page that returns to them, goes to their own screen.
  it("sends the preferences to the receptionist's settings", () => {
    expect(receptionistPath(ID)).toBe(`/businesses/${ID}/receptionist`);
    expect(detailsPath(ID, "preferences")).toBe(receptionistPath(ID));
  });
});
