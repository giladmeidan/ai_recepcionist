// The detail a scenario is about (T369): where the owner puts right what a failed result points at. From the scenario's
// key, a code (`service.<id>`, `booking_free.<id>`, `out_of_policy.sunday`, ...), never from words of the draft.
import { UUID_PATTERN } from "../business/id";
import { detailsPath, receptionistPath } from "../business/sections";

export type DetailLink = {
  // What the link calls it: a key of `Simulation.about`.
  about:
    "service" | "services" | "policies" | "hours" | "rules" | "permissions" | "faqs" | "speech";
  href: string;
};

// `current`: the run is on the draft as it is now. An entry of an older draft may be gone, so its list is linked instead.
export function detailLink(businessId: string, key: string, current: boolean): DetailLink | null {
  const [kind, ...rest] = key.split(".");
  const about = rest.join(".");
  const service = (): DetailLink =>
    current && UUID_PATTERN.test(about)
      ? { about: "service", href: `${detailsPath(businessId, "services")}/${about}` }
      : { about: "services", href: detailsPath(businessId, "services") };
  const hours: DetailLink = { about: "hours", href: detailsPath(businessId, "hours") };
  switch (kind) {
    case "service":
      return service();
    case "policy":
      return { about: "policies", href: detailsPath(businessId, "policies") };
    case "handoff":
      return { about: "rules", href: `${receptionistPath(businessId)}#receptionist-rules` };
    case "booking_free":
      // `booking_free.<a service's id>` is about its length; `booking_free.<a day>` about that day.
      return UUID_PATTERN.test(about) ? service() : hours;
    case "booking_busy":
    case "out_of_policy":
      return hours;
    case "booking_off":
      return {
        about: "permissions",
        href: `${receptionistPath(businessId)}#receptionist-permissions`,
      };
    case "unknown":
      return { about: "faqs", href: detailsPath(businessId, "faqs") };
    case "language_switch":
      return { about: "speech", href: receptionistPath(businessId) };
    default:
      return null;
  }
}

// The day a short test's scenario is about, from its key (`booking_free.sunday`, `out_of_policy.2027-03-02`): a weekday as
// any date of it, a date as itself (`dated`), both at noon UTC to be written in that zone. Null: the key names no day.
const WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
const A_SUNDAY = Date.UTC(2023, 0, 1, 12);

export function dayOfKey(key: string): { on: Date; dated: boolean } | null {
  const about = key.slice(key.indexOf(".") + 1);
  const weekday = WEEKDAYS.indexOf(about);
  if (weekday >= 0) return { on: new Date(A_SUNDAY + weekday * 86_400_000), dated: false };
  if (!/^\d{4}-\d{2}-\d{2}$/.test(about)) return null;
  const on = new Date(`${about}T12:00:00Z`);
  return Number.isNaN(on.getTime()) ? null : { on, dated: true };
}
