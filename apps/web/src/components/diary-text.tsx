"use client";

import { useFormatter, useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import type { AppointmentView } from "../api/diary";
import { clockOf, localDay } from "../business/diary-time";
import { formatPhone } from "../business/phone-format";

// How the diary writes a day, a time and a phone (T349): always by the business's clock.

// A local date in words. It is the day, not an instant, so it is formatted in UTC.
export function useDayText() {
  const format = useFormatter();
  return (day: string) =>
    format.dateTime(new Date(`${day}T12:00:00Z`), {
      weekday: "long",
      day: "numeric",
      month: "long",
      timeZone: "UTC",
    });
}

// An appointment's day and times, in words so the order holds in Hebrew.
export function useWhen(timeZone: string) {
  const t = useTranslations("Diary.day");
  const day = useDayText();
  return ({ starts_at, ends_at }: { starts_at: string; ends_at: string }) =>
    t("when", {
      day: day(localDay(starts_at, timeZone)),
      from: clockOf(starts_at, timeZone),
      to: clockOf(ends_at, timeZone),
    });
}

// That the customer themself moved or cancelled it, through the receptionist (T353); null once the desk changed it.
export function useCustomerMark() {
  const t = useTranslations("Diary.day");
  return ({ customer_change }: Pick<AppointmentView, "customer_change">) =>
    customer_change === null
      ? null
      : t(customer_change === "moved" ? "movedByCustomer" : "cancelledByCustomer");
}

// Left to right, so the earlier time is read first.
export function Times({ from, to }: { from: string; to: string }) {
  return (
    <bdi dir="ltr" className="whitespace-nowrap tabular-nums">
      {from}–{to}
    </bdi>
  );
}

// A number as the diary stores it ("+972501234567"), for reading.
export const readPhone = (phone: string) => formatPhone(phone.replace(/^\+/, ""));

export function PhoneLink({
  phone,
  children,
  className,
}: {
  phone: string;
  children?: React.ReactNode;
  className?: string;
}) {
  return (
    <a
      href={`tel:${phone}`}
      className={cn(
        "inline-flex min-h-11 items-center gap-1 font-medium text-brand underline underline-offset-2 hover:text-brand-hover md:min-h-0",
        className,
      )}
    >
      {children}
      <bdi dir="ltr">{readPhone(phone)}</bdi>
    </a>
  );
}
