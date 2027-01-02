"use client";

import { useEffect, useRef, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Badge,
  Button,
  buttonVariants,
  ChevronForwardIcon,
  cn,
  EmptyState,
  Input,
  Label,
  PageHeader,
} from "@aibos/ui";
import type { AppointmentView, GiftDay, StaffView, TimeOffView } from "../api/diary";
import type { Affected } from "../business/diary-actions";
import { closedOn, isDay, layoutDay, weekOf, type DatedDay } from "../business/diary-day";
import { addDays, localDay } from "../business/diary-time";
import { diaryPath, diarySwitchPath, staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { AddAppointment } from "./diary-add";
import { AppointmentDialog, type Change } from "./diary-appointment";
import { BlockTime, DayTimeOff } from "./diary-block";
import { DiaryGrid } from "./diary-grid";
import { AppointmentRows } from "./diary-list";
import { AffectedList } from "./diary-staff-time-off";
import type { Treatment } from "./diary-staff-screen";
import { PhoneLink, useDayText, useWhen } from "./diary-text";
import { WaitlistButton } from "./diary-waitlist-count";
import { TeamIcon } from "./team-icon";

// "יומן" (T349, the booking diary's second screen): one day of the business. From `md` a column per person; below it a
// week strip, a filter by person and a list by time. The desk adds, moves, cancels and marks; the owner and an
// administrator also block time; a viewer reads. Nothing here tells a customer anything, and every change says so. While
// the appointments are copied back to Google, and after the move, everyone only reads, and it says why (T354).

const LINK = "font-medium text-brand underline underline-offset-2 hover:text-brand-hover";

type Notice =
  | { kind: "added" | Change; appointment: AppointmentView }
  | { kind: "blocked"; affected: Affected[]; everyone: boolean };

export function DiaryScreen({
  businessId,
  timeZone,
  day,
  today,
  desk: books,
  manage: edits,
  locked = null,
  staff,
  services,
  appointments,
  gift = null,
  timeOff,
  dated,
  waitlist = false,
}: {
  businessId: string;
  timeZone: string;
  // The day shown and the business's today, YYYY-MM-DD.
  day: string;
  today: string;
  // Owner, administrator or operator: the appointments. Owner or administrator: blocked time.
  desk: boolean;
  manage: boolean;
  // `paused`: being copied back to Google. `before`: Google Calendar is used now, and these are the ones from before.
  locked?: "paused" | "before" | null;
  staff: StaffView[];
  services: Treatment[];
  // Those that overlap the day, cancelled ones too.
  appointments: AppointmentView[];
  // The gift's marks beside them (T373); null while off or on Google.
  gift?: GiftDay | null;
  timeOff: TimeOffView[];
  // The business's opening hours as the Brain holds them; only the dated ones count here.
  dated: DatedDay[];
  // The salon keeps a waiting list (T394), and the diary is open to change.
  waitlist?: boolean;
}) {
  const desk = books && locked === null;
  const manage = edits && locked === null;
  const t = useTranslations("Diary.day");
  const done = useTranslations("Diary.done");
  const blocked = useTranslations("Diary.block");
  const locale = useLocale();
  const format = useFormatter();
  const router = useRouter();
  const dayText = useDayText();
  const when = useWhen(timeZone);
  const [moving, start] = useTransition();
  const [adding, setAdding] = useState({ open: false, count: 0 });
  const [blocking, setBlocking] = useState({ open: false, count: 0 });
  // The dialog stays while closed, so it gives the focus back. Each opening is a new `key`.
  const [chosen, setChosen] = useState<{
    appointment: AppointmentView;
    open: boolean;
    count: number;
  } | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [person, setPerson] = useState<string | null>(null);
  // The date field holds what is typed until it is a whole date.
  const [typed, setTyped] = useState({ day, value: day });
  if (typed.day !== day) setTyped({ day, value: day });
  const said = useRef<HTMLDivElement>(null);

  // With no day the server decides it.
  const href = (to?: string) => getPathname({ href: diaryPath(businessId, to), locale });
  const go = (to?: string) => start(() => router.push(href(to)));

  // A plain link (a new tab, no script), followed in place so the screen says it is loading.
  const dayLink = (to?: string) => ({
    href: href(to),
    onClick: (event: React.MouseEvent) => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return;
      event.preventDefault();
      go(to);
    },
  });

  // What opened a dialog may be gone once it closes (a cancelled appointment): then the focus goes to what is said.
  useEffect(() => {
    if (notice === null) return;
    const later = setTimeout(() => {
      if (document.activeElement === document.body) said.current?.focus();
    }, 100);
    return () => clearTimeout(later);
  }, [notice]);

  const layout = layoutDay({
    day,
    timeZone,
    staff,
    appointments,
    timeOff,
    dated,
  });
  // One source for the day and the window: what the API marked.
  const due = new Set(
    Object.entries(gift?.marks ?? {}).flatMap(([appointment, mark]) =>
      mark.due ? [appointment] : [],
    ),
  );
  const held = appointments.filter((one) => one.status !== "cancelled");
  const cancelled = appointments.filter((one) => one.status === "cancelled");
  // Said on the closed list itself (T353): the desk must not have to open it to learn that a customer cancelled.
  const byCustomer = cancelled.filter((one) => one.customer_change === "cancelled").length;
  const people = layout.columns.map((column) => column.person);
  const filtered = people.some((one) => one.id === person) ? person : null;
  const listed = held.filter((one) => filtered === null || one.staff_id === filtered);

  const open = (appointment: AppointmentView) => {
    setNotice(null);
    setChosen((now) => ({ appointment, open: true, count: (now?.count ?? 0) + 1 }));
  };
  const closeChosen = () => setChosen((now) => now && { ...now, open: false });

  const actions = ((staff.length > 0 && (manage || desk)) || waitlist) && (
    <>
      {/* The day is read again after every change here: then how many fit is asked again too. */}
      {waitlist && <WaitlistButton businessId={businessId} draw={appointments} />}
      {staff.length > 0 && manage && (
        <Button
          type="button"
          variant="secondary"
          onClick={() => {
            setNotice(null);
            setBlocking((now) => ({ open: true, count: now.count + 1 }));
          }}
        >
          {t("block")}
        </Button>
      )}
      {staff.length > 0 && desk && (
        <Button
          type="button"
          onClick={() => {
            setNotice(null);
            setAdding((now) => ({ open: true, count: now.count + 1 }));
          }}
        >
          {t("add")}
        </Button>
      )}
    </>
  );

  function noticeText(one: Exclude<Notice, { kind: "blocked" }>) {
    const { appointment } = one;
    return done(one.kind, {
      customer: appointment.customer_name,
      when: when(appointment),
      person: staff.find((p) => p.id === appointment.staff_id)?.name ?? "",
    });
  }
  // The changes a customer would want to know of.
  const toTell = notice !== null && ["added", "moved", "cancelled"].includes(notice.kind);
  const noticeDay =
    notice !== null && notice.kind !== "blocked"
      ? localDay(notice.appointment.starts_at, timeZone)
      : null;

  return (
    <main className="flex min-w-0 flex-col gap-4" aria-busy={moving || undefined}>
      <PageHeader title={t("title")} description={t("lead")} actions={actions || undefined} />
      {locked !== null && (
        <Alert
          tone={locked === "paused" ? "warning" : "info"}
          actions={
            locked === "paused" && edits ? (
              <a
                href={getPathname({ href: diarySwitchPath(businessId), locale })}
                className={cn(buttonVariants({ variant: "secondary" }))}
              >
                {t("toSwitch")}
              </a>
            ) : undefined
          }
          data-locked={locked}
        >
          <p>{t(locked === "paused" && !edits ? "pausedOthers" : locked)}</p>
        </Alert>
      )}
      {!books && (
        <p className="text-small text-muted-foreground" data-read-only>
          {t("readOnly")}
        </p>
      )}

      {staff.length === 0 ? (
        <EmptyState
          icon={<TeamIcon />}
          title={t("noStaffTitle")}
          description={t("noStaffText")}
          action={
            <a
              href={getPathname({ href: staffPath(businessId), locale })}
              className={cn(buttonVariants({ variant: "secondary" }))}
            >
              {t("toStaff")}
            </a>
          }
        />
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-2">
            <a
              {...dayLink(addDays(day, -1))}
              aria-label={t("previous")}
              className={cn(buttonVariants({ variant: "secondary", size: "icon" }))}
            >
              {/* The kit's arrow turns with the language; a turned box makes it point back in both. */}
              <span className="flex -scale-x-100">
                <ChevronForwardIcon />
              </span>
            </a>
            {/* Not `today`: on a page left open overnight that is yesterday. */}
            <a {...dayLink()} className={cn(buttonVariants({ variant: "secondary" }))}>
              {t("today")}
            </a>
            <a
              {...dayLink(addDays(day, 1))}
              aria-label={t("next")}
              className={cn(buttonVariants({ variant: "secondary", size: "icon" }))}
            >
              <ChevronForwardIcon />
            </a>
            <div className="flex min-w-40 flex-1 items-center gap-2 sm:flex-none">
              <Label htmlFor="diary-day" className="sr-only">
                {t("date")}
              </Label>
              <Input
                id="diary-day"
                type="date"
                value={typed.value}
                onChange={(event) => {
                  const value = event.target.value;
                  setTyped({ day, value });
                  if (isDay(value) && value !== day) go(value);
                }}
              />
            </div>
          </div>

          <div className="flex flex-wrap items-baseline gap-x-3">
            <h2 className="text-h2 text-foreground">{dayText(day)}</h2>
            <p className="text-sm text-muted-foreground" data-count>
              {t("count", { count: held.length })}
            </p>
          </div>
          {closedOn(dated, day) && (
            <Alert tone="warning">
              <p>{t("closed")}</p>
            </Alert>
          )}

          <div
            ref={said}
            tabIndex={-1}
            role="status"
            className={notice === null ? "sr-only" : undefined}
          >
            {notice !== null && notice.kind !== "blocked" && (
              <Alert tone="success" data-notice={notice.kind}>
                <p>{noticeText(notice)}</p>
                {toTell && (
                  <p className="flex flex-wrap items-center gap-x-3">
                    <span>{done("notTold")}</span>
                    <PhoneLink phone={notice.appointment.phone}>{done("call")}</PhoneLink>
                  </p>
                )}
                {noticeDay !== null && noticeDay !== day && (
                  <a {...dayLink(noticeDay)} className={LINK}>
                    {done("showDay")}
                  </a>
                )}
              </Alert>
            )}
            {notice?.kind === "blocked" && (
              <Alert tone="success" title={blocked("added")} data-notice="blocked">
                {notice.affected.length === 0 ? (
                  <p>{blocked("addedNone")}</p>
                ) : (
                  <>
                    <p>{blocked("addedSome", { count: notice.affected.length })}</p>
                    <AffectedList
                      businessId={businessId}
                      appointments={notice.affected}
                      timeZone={timeZone}
                      staff={notice.everyone ? staff : null}
                    />
                  </>
                )}
              </Alert>
            )}
          </div>

          <div className={cn("flex flex-col gap-4", moving && "opacity-60")}>
            {held.length === 0 && (
              <p className="text-sm text-muted-foreground" data-empty>
                {t("empty")}
              </p>
            )}
            <div className="hidden md:block">
              <DiaryGrid layout={layout} due={due} timeZone={timeZone} onOpen={open} />
            </div>

            <div className="flex flex-col gap-3 md:hidden" data-phone>
              <nav aria-label={t("week")}>
                <ul className="grid grid-cols-7 gap-1">
                  {weekOf(day).map((one) => {
                    const date = new Date(`${one}T12:00:00Z`);
                    return (
                      <li key={one}>
                        <a
                          {...dayLink(one)}
                          aria-label={dayText(one)}
                          aria-current={one === day ? "date" : undefined}
                          className={cn(
                            "flex min-h-12 flex-col items-center justify-center rounded-lg border text-caption",
                            one === day
                              ? "border-primary bg-primary text-primary-foreground"
                              : "bg-card text-foreground",
                          )}
                        >
                          <span aria-hidden="true">
                            {format.dateTime(date, { weekday: "narrow", timeZone: "UTC" })}
                          </span>
                          <span aria-hidden="true" className="text-sm font-semibold">
                            {format.dateTime(date, { day: "numeric", timeZone: "UTC" })}
                          </span>
                        </a>
                      </li>
                    );
                  })}
                </ul>
              </nav>
              {people.length > 1 && (
                <div role="group" aria-label={t("filter")} className="flex flex-wrap gap-2">
                  {[null, ...people].map((one) => (
                    <Button
                      key={one?.id ?? "all"}
                      type="button"
                      variant={(one?.id ?? null) === filtered ? "default" : "secondary"}
                      aria-pressed={(one?.id ?? null) === filtered}
                      onClick={() => setPerson(one?.id ?? null)}
                    >
                      {one === null ? t("all") : <bdi>{one.name}</bdi>}
                    </Button>
                  ))}
                </div>
              )}
              <section aria-label={t("list")} data-list>
                {listed.length === 0 ? (
                  held.length > 0 && (
                    <p className="text-sm text-muted-foreground">{t("listEmpty")}</p>
                  )
                ) : (
                  <AppointmentRows
                    appointments={listed}
                    staff={staff}
                    due={due}
                    timeZone={timeZone}
                    onOpen={open}
                  />
                )}
              </section>
            </div>

            <DayTimeOff
              key={day}
              businessId={businessId}
              timeZone={timeZone}
              manage={manage}
              entries={timeOff}
              staff={staff}
            />

            {cancelled.length > 0 && (
              <details className="rounded-xl border bg-card px-4" data-cancelled>
                <summary className="flex min-h-11 cursor-pointer flex-wrap items-center gap-2 text-sm font-medium">
                  {t("cancelled", { count: cancelled.length })}
                  {byCustomer > 0 && (
                    <Badge tone="brand" data-by-customer>
                      {t("cancelledByCustomers", { count: byCustomer })}
                    </Badge>
                  )}
                </summary>
                <div className="pb-4">
                  <AppointmentRows
                    appointments={cancelled}
                    staff={staff}
                    timeZone={timeZone}
                    onOpen={open}
                  />
                </div>
              </details>
            )}
          </div>
        </>
      )}

      {desk && (
        <AddAppointment
          key={`add-${adding.count}`}
          open={adding.open}
          businessId={businessId}
          timeZone={timeZone}
          today={today}
          day={day}
          staff={staff}
          services={services}
          onClose={() => setAdding((now) => ({ ...now, open: false }))}
          onAdded={(appointment) => {
            setAdding((now) => ({ ...now, open: false }));
            setNotice({ kind: "added", appointment });
          }}
        />
      )}
      {manage && (
        <BlockTime
          key={`block-${blocking.count}`}
          open={blocking.open}
          businessId={businessId}
          timeZone={timeZone}
          today={today}
          day={day}
          staff={staff}
          onClose={() => setBlocking((now) => ({ ...now, open: false }))}
          onAdded={(affected, everyone) => {
            setBlocking((now) => ({ ...now, open: false }));
            setNotice({ kind: "blocked", affected, everyone });
          }}
        />
      )}
      {chosen !== null && (
        <AppointmentDialog
          key={`appointment-${chosen.count}`}
          open={chosen.open}
          // As it is now: a refused change reads the day again.
          appointment={
            appointments.find((one) => one.id === chosen.appointment.id) ?? chosen.appointment
          }
          businessId={businessId}
          timeZone={timeZone}
          today={today}
          staff={staff}
          services={services}
          desk={desk}
          gift={gift}
          onClose={closeChosen}
          onDone={(kind, appointment) => {
            closeChosen();
            setNotice({ kind, appointment });
          }}
        />
      )}
    </main>
  );
}
