"use client";

import { useId } from "react";
import { useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import type { AppointmentView } from "../api/diary";
import type { GridAppointment, Layout } from "../business/diary-day";
import { MIN_MINUTES } from "../business/diary-day";
import { clockOf } from "../business/diary-time";
import { Times, useCustomerMark, useWhen } from "./diary-text";

// The day from `md`: a column per person, the hours down its side. Each column is a list in the order of the day, and
// each entry says its times in words; the hour lines are decoration. Many people scroll inside the grid's own box.

const PX = 1.4; // a minute
// From this height the customer's mark has a third line of its own.
const MARK_LINE = 66;
const HEAD = "flex h-14 flex-col justify-center border-b px-3";

function Appointment({
  item,
  gift,
  timeZone,
  onOpen,
}: {
  item: GridAppointment;
  // A gift is due on it (T373).
  gift: boolean;
  timeZone: string;
  onOpen: (appointment: AppointmentView) => void;
}) {
  const t = useTranslations("Diary.day");
  const when = useWhen(timeZone);
  const one = item.appointment;
  const [from, to] = [clockOf(one.starts_at, timeZone), clockOf(one.ends_at, timeZone)];
  const height = Math.max(item.height, MIN_MINUTES) * PX;
  const noShow = one.status === "no_show";
  const mark = useCustomerMark()(one);
  const ownLine = mark !== null && height >= MARK_LINE;
  // A cancelled one is never drawn here, so where space lacks the short word is "moved".
  const shortMark = mark !== null && !ownLine ? t("movedShort") : null;
  // On its own line's start where there is one, which is never cut; else after the name, which gives way to it.
  const giftAfterName = gift && height < 40;
  const notes = [
    gift ? t("gift") : null,
    noShow ? t("noShow") : null,
    mark,
    item.before ? t("fromBefore") : null,
    item.after ? t("toAfter") : null,
  ].filter((note) => note !== null);
  const words = t("appointmentText", {
    customer: one.customer_name,
    from: item.before || item.after ? when(one) : from,
    to,
    service: one.service_name,
  });

  return (
    <li
      className="absolute z-sticky p-px"
      style={{
        top: item.top * PX,
        height,
        insetInlineStart: `${(item.lane / item.lanes) * 100}%`,
        width: `${100 / item.lanes}%`,
      }}
    >
      <button
        type="button"
        onClick={() => onOpen(one)}
        aria-label={[words, ...notes].join(", ")}
        data-appointment={one.status}
        className={cn(
          "flex size-full flex-col overflow-hidden rounded-lg border px-2 text-start text-caption text-foreground",
          noShow ? "border-dashed border-input bg-card" : "border-accent-border bg-accent",
          height >= 44 ? "justify-start py-1" : "justify-center",
        )}
      >
        {/* The name first, at its full width up to the line's: what follows it is cut, never the name. */}
        <span className="flex max-w-full">
          <span
            className={cn(
              "max-w-full truncate font-semibold",
              giftAfterName ? "min-w-0" : "shrink-0",
            )}
          >
            <bdi>{one.customer_name}</bdi>
          </span>
          {giftAfterName && (
            <span className="shrink-0 font-semibold text-brand" data-mark="gift">
              &nbsp;· {t("gift")}
            </span>
          )}
          <span className="min-w-0 truncate font-semibold">
            {height < 40 && (
              <>
                &nbsp;·{" "}
                <bdi dir="ltr" className="tabular-nums">
                  {from}
                </bdi>
              </>
            )}
            {noShow && <span className="text-warning">&nbsp;· {t("noShow")}</span>}
            {shortMark !== null && (
              <span className="text-brand" data-mark="short">
                &nbsp;· {shortMark}
              </span>
            )}
          </span>
        </span>
        {height >= 40 && (
          <span className="max-w-full truncate">
            {gift && (
              <span className="font-semibold text-brand" data-mark="gift">
                {t("gift")} ·{" "}
              </span>
            )}
            <Times from={from} to={to} /> · <bdi>{one.service_name}</bdi>
          </span>
        )}
        {ownLine && (
          <span className="max-w-full truncate font-semibold text-brand" data-mark="line">
            {mark}
          </span>
        )}
      </button>
    </li>
  );
}

export function DiaryGrid({
  layout,
  due,
  timeZone,
  onOpen,
}: {
  layout: Layout;
  // The appointments a gift is due on.
  due: ReadonlySet<string>;
  timeZone: string;
  onOpen: (appointment: AppointmentView) => void;
}) {
  const t = useTranslations("Diary.day");
  const id = useId();
  const height = layout.length * PX;
  // The last label would otherwise be cut off at the foot.
  const room = "py-2";

  return (
    <div
      role="region"
      aria-label={t("gridLabel")}
      tabIndex={0}
      className="overflow-x-auto overscroll-x-contain rounded-xl border bg-card"
      data-grid
    >
      <div className="flex min-w-fit">
        <div
          aria-hidden="true"
          className="sticky start-0 z-dropdown w-14 shrink-0 border-e bg-card"
        >
          <div className={HEAD} />
          <div className={room}>
            <div className="relative" style={{ height }}>
              {layout.ticks.map((tick) => (
                <span
                  key={tick.top}
                  dir="ltr"
                  className="absolute inset-x-0 -translate-y-1/2 text-center text-caption text-muted-foreground tabular-nums"
                  style={{ top: tick.top * PX }}
                >
                  {tick.clock}
                </span>
              ))}
            </div>
          </div>
        </div>
        {layout.columns.map((column) => (
          <section
            key={column.person.id}
            aria-labelledby={`${id}-${column.person.id}`}
            className="min-w-40 flex-1 border-s first-of-type:border-s-0"
            data-column
          >
            <div className={HEAD}>
              <h3
                id={`${id}-${column.person.id}`}
                className="truncate text-sm font-semibold text-foreground"
              >
                <bdi>{column.person.name}</bdi>
              </h3>
              <span className="text-caption text-muted-foreground">
                {column.hours ? <Times {...column.hours} /> : t("off")}
              </span>
            </div>
            <div className={room}>
              <ul className="relative" style={{ height }}>
                {layout.ticks.map((tick) => (
                  <li
                    key={`line-${tick.top}`}
                    aria-hidden="true"
                    className="absolute inset-x-0 border-t"
                    style={{ top: tick.top * PX }}
                  />
                ))}
                {column.items.map((item) =>
                  item.kind === "appointment" ? (
                    <Appointment
                      key={item.appointment.id}
                      item={item}
                      gift={due.has(item.appointment.id)}
                      timeZone={timeZone}
                      onOpen={onOpen}
                    />
                  ) : (
                    <li
                      key={`${item.kind}-${item.from}-${item.top}`}
                      // A time off may lie under an appointment made before it: its words stand at its foot.
                      className={cn(
                        "absolute inset-x-1 flex flex-col overflow-hidden rounded-lg bg-muted px-2 text-caption text-muted-foreground",
                        item.kind === "blocked" && "justify-end border border-input",
                      )}
                      style={{ top: item.top * PX, height: item.height * PX }}
                      data-busy={item.kind}
                    >
                      <span aria-hidden="true">
                        {t(item.kind)} · <Times from={item.from} to={item.to} />
                      </span>
                      <span className="sr-only">
                        {t("blockText", { label: t(item.kind), from: item.from, to: item.to })}
                      </span>
                    </li>
                  ),
                )}
              </ul>
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
