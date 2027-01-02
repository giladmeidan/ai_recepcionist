"use client";

import { useTranslations } from "next-intl";
import { Badge } from "@aibos/ui";
import type { AppointmentView, StaffView } from "../api/diary";
import { clockOf } from "../business/diary-time";
import { useCustomerMark } from "./diary-text";

// Appointments as rows, by time: the day below `md`, and the cancelled ones at every width.
export function AppointmentRows({
  appointments,
  staff,
  due,
  timeZone,
  onOpen,
}: {
  appointments: AppointmentView[];
  staff: StaffView[];
  // The appointments a gift is due on (T373).
  due?: ReadonlySet<string>;
  timeZone: string;
  onOpen: (appointment: AppointmentView) => void;
}) {
  const t = useTranslations("Diary.day");
  const markOf = useCustomerMark();
  return (
    <ul className="flex flex-col gap-2">
      {appointments.map((one) => (
        <li key={one.id}>
          <button
            type="button"
            onClick={() => onOpen(one)}
            data-appointment={one.status}
            className="flex min-h-16 w-full items-center gap-3 rounded-xl border bg-card px-4 py-2 text-start hover:bg-secondary"
          >
            <bdi dir="ltr" className="text-sm font-semibold tabular-nums">
              {clockOf(one.starts_at, timeZone)}
            </bdi>
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="truncate text-sm font-semibold text-foreground">
                <bdi>{one.customer_name}</bdi>
              </span>
              <span className="truncate text-small text-muted-foreground">
                <bdi>{one.service_name}</bdi> ·{" "}
                <bdi>{staff.find((person) => person.id === one.staff_id)?.name}</bdi>
              </span>
            </span>
            {one.status === "no_show" && <Badge tone="warning">{t("noShow")}</Badge>}
            {one.customer_change !== null && <Badge tone="brand">{markOf(one)}</Badge>}
            {due?.has(one.id) && (
              <Badge tone="brand" data-mark="gift">
                {t("gift")}
              </Badge>
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}
