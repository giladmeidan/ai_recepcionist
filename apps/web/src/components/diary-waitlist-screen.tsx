"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Badge,
  Button,
  buttonVariants,
  cn,
  ConfirmDialog,
  EmptyState,
  PageHeader,
} from "@aibos/ui";
import type { AppointmentView, StaffView } from "../api/diary";
import type { WaitlistRow, WaitlistView } from "../api/diary-waitlist";
import { clockOf, localDay } from "../business/diary-time";
import {
  markCalledAction,
  removeFromWaitlistAction,
  type WaitlistState,
} from "../business/diary-waitlist-actions";
import { diaryPath, diarySettingsPath, diarySwitchPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { BACK_LINE, BACK_LINK } from "./back-link";
import { AddAppointment, type FromWaitlist } from "./diary-add";
import { AppointmentDialog, type Change, type MoveFromWaitlist } from "./diary-appointment";
import { ProblemAlert } from "./diary-problem";
import type { Treatment } from "./diary-staff-screen";
import { useActionForm, useDiaryAction, useFocusBack } from "./diary-staff-status";
import { PhoneLink, readPhone, useWhen } from "./diary-text";
import { AddToWaitlist } from "./diary-waitlist-add";
import { useWaitlistProblem } from "./diary-waitlist-problem";
import { useAsked, useMoment, useShortDay, useSince } from "./diary-waitlist-text";
import { PhoneIcon } from "./phone-icon";
import { TeamIcon } from "./team-icon";

// "רשימת המתנה" (T394), under "יומן": who fits a free time now, and who still waits, in the API's order. From `xl` the
// rows are one card with their actions at the end; below it each is a card of its own. The desk phones, marks that it did,
// books or moves from the row (which ends the request) and removes; a viewer reads. Nothing here tells a customer
// anything, and no time is held.

const LINK = "font-medium text-brand underline underline-offset-2 hover:text-brand-hover";

// Why there is no list: turned off, on Google, or the diary stands still (T354).
export type NoList = "off" | "google" | "paused";

function Header({ businessId, actions }: { businessId: string; actions?: React.ReactNode }) {
  const t = useTranslations("Diary.waitlist");
  const locale = useLocale();
  return (
    <header>
      <p className={BACK_LINE}>
        <a href={getPathname({ href: diaryPath(businessId), locale })} className={BACK_LINK}>
          {t("toDiary")}
        </a>
      </p>
      <PageHeader title={t("title")} description={t("lead")} actions={actions} />
    </header>
  );
}

export function NoWaitlist({
  businessId,
  why,
  manage,
}: {
  businessId: string;
  why: NoList;
  // Who may turn it on, or finish the move.
  manage: boolean;
}) {
  const t = useTranslations("Diary.waitlist.none");
  const locale = useLocale();
  const way = why === "off" ? diarySettingsPath : why === "paused" ? diarySwitchPath : null;
  return (
    <main className="flex flex-col gap-4">
      <Header businessId={businessId} />
      <Alert
        tone="info"
        data-no-list={why}
        actions={
          manage && way !== null ? (
            <a
              href={getPathname({ href: way(businessId), locale })}
              className={cn(buttonVariants({ variant: "secondary" }))}
            >
              {t(why === "off" ? "toSettings" : "toSwitch")}
            </a>
          ) : undefined
        }
      >
        <p>{t(why)}</p>
      </Alert>
    </main>
  );
}

type Notice =
  | { kind: Change | "added"; appointment: AppointmentView }
  | { kind: "listed"; row: WaitlistRow; replaced: boolean; cut: boolean }
  | { kind: "unlisted"; name: string }
  // About the row that was pressed.
  | { kind: "called" | "uncalled" };

// What was stopped: a mark on the row that was pressed, or the removal that was asked about.
type Problem = { of: "mark" | "remove"; text: string };

type Press = "call" | "add" | "move" | "remove";

function Row({
  row,
  headingId,
  today,
  timeZone,
  staff,
  services,
  desk,
  busy,
  problem,
  onPress,
  onUndo,
}: {
  row: WaitlistRow;
  // The name takes the focus after a press that moved the row.
  headingId: string;
  today: string;
  timeZone: string;
  staff: StaffView[];
  services: Treatment[];
  desk: boolean;
  // What runs on this row: a press, or the undo of the stretch that starts then.
  busy: string | null;
  // What stopped the last press on this row: said here, where the press was.
  problem: string | null;
  onPress: (press: Press, button: HTMLElement) => void;
  onUndo: (startsAt: string, button: HTMLElement) => void;
}) {
  const t = useTranslations("Diary.waitlist");
  const asked = useAsked(today, timeZone);
  const since = useSince(today, timeZone);
  const moment = useMoment(timeZone);
  const short = useShortDay();
  const { fit, appointment } = row;
  const service = services.find((one) => one.id === row.service_id);
  const person = (id: string) => staff.find((one) => one.id === id);
  const wanted = row.staff_id === null ? null : person(row.staff_id);
  const off = busy !== null;
  // A screen reader hears whose button it is.
  const named = (press: string) => t("rowLabel", { press, name: row.customer_name });
  const calledOn = row.called_at === null ? null : localDay(row.called_at, timeZone);

  return (
    <li
      data-row={row.customer_name}
      className="flex flex-col gap-3 rounded-xl border bg-card p-4 shadow-xs xl:grid xl:grid-cols-[minmax(0,1fr)_11rem_30rem] xl:items-center xl:gap-x-5 xl:rounded-none xl:border-0 xl:border-t xl:bg-transparent xl:px-5 xl:shadow-none"
    >
      <div
        className={cn("flex min-w-0 flex-col gap-1 text-sm wrap-anywhere", !fit && "xl:col-span-2")}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 flex-wrap items-baseline gap-x-3">
            <h3 id={headingId} tabIndex={-1} className="text-base font-semibold text-foreground">
              <bdi>{row.customer_name}</bdi>
            </h3>
            <bdi dir="ltr" className="text-muted-foreground tabular-nums">
              {readPhone(row.phone)}
            </bdi>
          </div>
          {desk && (
            <Button
              type="button"
              variant="ghost"
              className="-my-2.5 -me-3 px-3 underline underline-offset-4 xl:hidden"
              disabled={off}
              aria-label={t("removeLabel", { name: row.customer_name })}
              onClick={(event) => onPress("remove", event.currentTarget)}
            >
              {t("remove")}
            </Button>
          )}
        </div>
        <p className="text-foreground">
          {service ? <bdi>{service.name}</bdi> : t("noService")}
          {" · "}
          {row.staff_id === null ? t("anybody") : <bdi>{wanted?.name ?? ""}</bdi>}
          {wanted && !wanted.is_active && ` ${t("inactive")}`}
        </p>
        <p className="text-muted-foreground">
          {asked(row)}
          {" · "}
          {since(row.created_at)}
        </p>
        {(!service || service.duration === null) && (
          <p className="text-small text-warning">{t("noFitEver")}</p>
        )}
        {appointment && (
          <p>
            <Badge tone="brand" className="h-auto min-h-5.5 whitespace-normal">
              {t("there", { when: moment(appointment.starts_at) })}
            </Badge>
          </p>
        )}
        {row.called.length > 0 && (
          <ul className="flex flex-col" data-called>
            {calledOn !== null && (
              <li className="text-small text-muted-foreground">
                {t(calledOn === today ? "calledToday" : "calledOn", {
                  day: short(calledOn),
                  time: clockOf(row.called_at!, timeZone),
                })}
              </li>
            )}
            {row.called.map((stretch) => (
              <li key={stretch.starts_at} className="flex flex-wrap items-center gap-x-2">
                <span className="text-small text-muted-foreground">
                  {t("calledAbout", {
                    when: moment(stretch.starts_at),
                    until: clockOf(stretch.ends_at, timeZone),
                  })}
                </span>
                {desk && (
                  <Button
                    type="button"
                    variant="link"
                    className="px-1"
                    loading={busy === stretch.starts_at}
                    disabled={off}
                    aria-label={t("undoLabel", {
                      press: t("undoCall"),
                      name: row.customer_name,
                      when: moment(stretch.starts_at),
                    })}
                    onClick={(event) => onUndo(stretch.starts_at, event.currentTarget)}
                  >
                    {t("undoCall")}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {fit && (
        <p
          data-fit
          className="flex flex-wrap items-baseline gap-x-1.5 rounded-lg bg-accent px-3 py-2 text-sm xl:flex-col xl:bg-transparent xl:p-0"
        >
          <span className="text-muted-foreground xl:text-small">{t("freeNow")}</span>
          <span className="font-semibold text-foreground">
            {moment(fit.starts_at)} · <bdi>{person(fit.staff_id)?.name ?? ""}</bdi>
          </span>
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2 xl:justify-end">
        <a
          href={`tel:${row.phone}`}
          aria-label={t("call", { name: row.customer_name, phone: readPhone(row.phone) })}
          className={cn(buttonVariants({ variant: "secondary" }), "px-3.5")}
        >
          <PhoneIcon />
        </a>
        {desk && fit && (
          <>
            <Button
              type="button"
              variant="secondary"
              loading={busy === "call"}
              disabled={off}
              aria-label={named(t("called"))}
              onClick={(event) => onPress("call", event.currentTarget)}
            >
              {t("called")}
            </Button>
            <Button
              type="button"
              className="max-sm:flex-1"
              disabled={off}
              aria-label={named(t(appointment ? "move" : "book"))}
              onClick={(event) => onPress(appointment ? "move" : "add", event.currentTarget)}
            >
              {t(appointment ? "move" : "book")}
            </Button>
            {appointment && (
              <Button
                type="button"
                variant="secondary"
                disabled={off}
                aria-label={named(t("another"))}
                onClick={(event) => onPress("add", event.currentTarget)}
              >
                {t("another")}
              </Button>
            )}
          </>
        )}
        {desk && (
          <Button
            type="button"
            variant="ghost"
            className="px-3 underline underline-offset-4 max-xl:hidden"
            disabled={off}
            aria-label={t("removeLabel", { name: row.customer_name })}
            onClick={(event) => onPress("remove", event.currentTarget)}
          >
            {t("remove")}
          </Button>
        )}
      </div>
      <div className={problem === null ? "sr-only" : "xl:col-span-3"}>
        <ProblemAlert>{problem}</ProblemAlert>
      </div>
    </li>
  );
}

export function WaitlistScreen({
  businessId,
  timeZone,
  today,
  desk,
  list,
  staff,
  services,
}: {
  businessId: string;
  timeZone: string;
  // The salon's today, YYYY-MM-DD.
  today: string;
  // Owner, administrator or operator.
  desk: boolean;
  list: WaitlistView;
  staff: StaffView[];
  services: Treatment[];
}) {
  const t = useTranslations("Diary.waitlist");
  const done = useTranslations("Diary.done");
  const locale = useLocale();
  const when = useWhen(timeZone);
  const moment = useMoment(timeZone);
  const asked = useAsked(today, timeZone);
  const short = useShortDay();
  const problemText = useWaitlistProblem();
  const actionForm = useActionForm(businessId);
  const id = useId();
  // Each dialog stays while closed, so it gives the focus back; each opening is a new `key`. They hold the row as it was
  // pressed: a list that is read again meanwhile takes nothing typed away.
  const [adding, setAdding] = useState({ open: false, count: 0 });
  const [booking, setBooking] = useState<{
    from: FromWaitlist;
    open: boolean;
    count: number;
  } | null>(null);
  const [moving, setMoving] = useState<{
    from: MoveFromWaitlist;
    appointment: AppointmentView;
    open: boolean;
    count: number;
  } | null>(null);
  const [removing, setRemoving] = useState<{ row: WaitlistRow; open: boolean } | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  // What runs, and on which row.
  const [press, setPress] = useState<{ row: WaitlistRow; what: string } | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const said = useRef<HTMLDivElement>(null);
  const stopped = useRef<HTMLDivElement>(null);

  const stop = (of: Problem["of"], next: WaitlistState) => {
    const text = problemText(next);
    setProblem(text === null ? null : { of, text });
  };
  const marked = (next: WaitlistState) => {
    stop("mark", next);
    if (next.status === "called" || next.status === "uncalled") setNotice({ kind: next.status });
  };
  const removed = (next: WaitlistState) => {
    stop("remove", next);
    if (next.status === "unlisted" || next.status === "gone") {
      setRemoving((now) => now && { ...now, open: false });
    }
    if (next.status === "unlisted" && removing) {
      setNotice({ kind: "unlisted", name: removing.row.customer_name });
    }
  };
  const [, mark, marking] = useDiaryAction(markCalledAction, marked);
  const [, remove, leaving] = useDiaryAction(removeFromWaitlistAction, removed);
  const pressed = useFocusBack(marking);

  // What was pressed may be gone once its row is: then the focus goes to what is said.
  useEffect(() => {
    if (notice === null && problem === null) return;
    const later = setTimeout(() => {
      if (document.activeElement === document.body) (problem ? stopped : said).current?.focus();
    }, 100);
    return () => clearTimeout(later);
  }, [notice, problem]);

  // A mark, and its undo, moves the row to the other part of the list, with the button that was pressed. What is said of
  // it waits for the list that was read after it.
  const before = press?.row;
  const now = list.rows.find((row) => row.id === before?.id);
  const called = notice?.kind === "called" || notice?.kind === "uncalled" ? notice : null;
  const drawn = now !== before ? called : null;
  useEffect(() => {
    const heading = drawn && document.getElementById(`${id}-${before?.id}`);
    if (!heading) return;
    heading.focus({ preventScroll: true });
    heading.closest("li")?.scrollIntoView({ block: "center" });
  }, [drawn, before, id]);
  // The row a problem is shown in; the one of a removal is in its question, while that is open.
  const about =
    problem && !removing?.open ? (problem.of === "mark" ? before : removing?.row)?.id : null;
  const aboutNone =
    problem !== null && !removing?.open && !list.rows.some(({ id }) => id === about);
  const callSaid = () => {
    if (!drawn || !before) return null;
    const name = before.customer_name;
    if (!now) return t("unlisted", { name });
    return now.fit
      ? t(`${drawn.kind}Next`, { name, when: moment(now.fit.starts_at) })
      : t(`${drawn.kind}None`, { name });
  };

  const fresh = () => {
    setNotice(null);
    setProblem(null);
  };
  const call = (row: WaitlistRow, startsAt: string, called: boolean, button: HTMLElement) => {
    fresh();
    pressed(button);
    setPress({ row, what: called ? "call" : startsAt });
    mark(actionForm({ waitlist_id: row.id, starts_at: startsAt, called: `${called}` }));
  };
  const onPress = (row: WaitlistRow, what: Press, button: HTMLElement) => {
    fresh();
    if (what === "remove") return setRemoving({ row, open: true });
    const { fit, appointment } = row;
    if (!fit) return;
    if (what === "call") return call(row, fit.starts_at, true, button);
    const from = { waitlistId: row.id, staffId: fit.staff_id, startsAt: fit.starts_at };
    if (what === "move" && appointment) {
      return setMoving((now) => ({ from, appointment, open: true, count: (now?.count ?? 0) + 1 }));
    }
    setBooking((now) => ({
      from: { ...from, name: row.customer_name, phone: row.phone, serviceId: row.service_id },
      open: true,
      count: (now?.count ?? 0) + 1,
    }));
  };

  const fits = list.rows.filter((row) => row.fit !== null);
  const waiting = list.rows.filter((row) => row.fit === null);
  const rows = (of: WaitlistRow[]) => (
    <ul className="flex flex-col gap-3 xl:gap-0">
      {of.map((row) => (
        <Row
          key={row.id}
          row={row}
          headingId={`${id}-${row.id}`}
          today={today}
          timeZone={timeZone}
          staff={staff}
          services={services}
          desk={desk}
          busy={marking && before?.id === row.id ? press!.what : null}
          problem={about === row.id ? problem!.text : null}
          onPress={(what, button) => onPress(row, what, button)}
          onUndo={(startsAt, button) => call(row, startsAt, false, button)}
        />
      ))}
    </ul>
  );
  const SECTION = "flex flex-col gap-3 xl:gap-0 xl:rounded-xl xl:border xl:bg-card xl:shadow-xs";
  const HEAD = "flex flex-col gap-1 xl:px-5 xl:pt-5 xl:pb-4";

  const add = desk && (
    <Button
      type="button"
      variant="secondary"
      onClick={() => {
        fresh();
        setAdding((now) => ({ open: true, count: now.count + 1 }));
      }}
    >
      {t("add")}
    </Button>
  );

  const booked = notice !== null && "appointment" in notice ? notice : null;
  return (
    <main className="flex min-w-0 flex-col gap-5">
      <Header businessId={businessId} actions={list.rows.length > 0 ? add : undefined} />
      {!desk && (
        <p className="text-small text-muted-foreground" data-read-only>
          {t("readOnly")}
        </p>
      )}
      <div
        ref={said}
        tabIndex={-1}
        role="status"
        className={notice === null || (called && !drawn) ? "sr-only" : undefined}
      >
        {booked && (
          <Alert tone="success" data-notice={booked.kind}>
            <p>
              {done(booked.kind, {
                customer: booked.appointment.customer_name,
                when: when(booked.appointment),
                person: staff.find((one) => one.id === booked.appointment.staff_id)?.name ?? "",
              })}
            </p>
            {(booked.kind === "added" || booked.kind === "moved") && <p>{t("closed")}</p>}
            <p className="flex flex-wrap items-center gap-x-3">
              <span>{done("notTold")}</span>
              <PhoneLink phone={booked.appointment.phone}>{done("call")}</PhoneLink>
            </p>
            <a
              href={getPathname({
                href: diaryPath(businessId, localDay(booked.appointment.starts_at, timeZone)),
                locale,
              })}
              className={LINK}
            >
              {done("showDay")}
            </a>
          </Alert>
        )}
        {notice?.kind === "listed" && (
          <Alert tone="success" data-notice="listed">
            <p>{t("listed", { name: notice.row.customer_name, asked: asked(notice.row) })}</p>
            {notice.cut && <p>{t("cut", { last: short(notice.row.last_day, true) })}</p>}
            {notice.replaced && <p data-replaced>{t("replaced")}</p>}
          </Alert>
        )}
        {notice?.kind === "unlisted" && (
          <Alert tone="success" data-notice="unlisted">
            <p>{t("unlisted", { name: notice.name })}</p>
          </Alert>
        )}
        {drawn && (
          <Alert tone="success" data-notice={drawn.kind}>
            <p>{callSaid()}</p>
          </Alert>
        )}
      </div>
      {/* About a row that is not there any more. */}
      <div ref={stopped} tabIndex={-1} className={aboutNone ? undefined : "sr-only"}>
        <ProblemAlert>{aboutNone ? problem.text : null}</ProblemAlert>
      </div>

      {list.rows.length === 0 ? (
        <EmptyState
          className="rounded-xl border bg-card"
          icon={<TeamIcon />}
          title={t("emptyTitle")}
          description={t(desk ? "emptyText" : "emptyReader")}
          action={add || undefined}
        />
      ) : (
        <>
          <section aria-labelledby={`${id}-fits`} className={SECTION} data-part="fits">
            <div className={HEAD}>
              <h2 id={`${id}-fits`} className="text-h3 text-foreground">
                {t("fitsTitle")}
              </h2>
              <p className="text-sm text-muted-foreground">
                {t(fits.length > 0 ? "fitsLead" : "fitsNone")}
              </p>
            </div>
            {fits.length > 0 && rows(fits)}
          </section>
          {waiting.length > 0 && (
            <section aria-labelledby={`${id}-waiting`} className={SECTION} data-part="waiting">
              <div className={HEAD}>
                <h2 id={`${id}-waiting`} className="text-h3 text-foreground">
                  {t("waitingTitle", { count: waiting.length })}
                </h2>
                <p className="text-sm text-muted-foreground">{t("waitingLead")}</p>
              </div>
              {rows(waiting)}
            </section>
          )}
        </>
      )}

      {desk && (
        <AddToWaitlist
          key={`list-${adding.count}`}
          open={adding.open}
          businessId={businessId}
          today={today}
          staff={staff}
          services={services}
          onClose={() => setAdding((now) => ({ ...now, open: false }))}
          onListed={(row, replaced, cut) => {
            setAdding((now) => ({ ...now, open: false }));
            setNotice({ kind: "listed", row, replaced, cut });
          }}
        />
      )}
      {booking !== null && (
        <AddAppointment
          key={`book-${booking.count}`}
          open={booking.open}
          businessId={businessId}
          timeZone={timeZone}
          today={today}
          day={today}
          staff={staff}
          services={services}
          from={booking.from}
          onClose={() => setBooking({ ...booking, open: false })}
          onAdded={(appointment) => {
            setBooking({ ...booking, open: false });
            setNotice({ kind: "added", appointment });
          }}
        />
      )}
      {moving !== null && (
        <AppointmentDialog
          key={`move-${moving.count}`}
          open={moving.open}
          appointment={moving.appointment}
          businessId={businessId}
          timeZone={timeZone}
          today={today}
          staff={staff}
          services={services}
          desk={desk}
          from={moving.from}
          onClose={() => setMoving({ ...moving, open: false })}
          onDone={(kind, appointment) => {
            setMoving({ ...moving, open: false });
            setNotice({ kind, appointment });
          }}
        />
      )}
      {removing !== null && (
        <ConfirmDialog
          open={removing.open}
          tone="destructive"
          loading={leaving}
          onCancel={() => {
            setRemoving({ ...removing, open: false });
            setProblem(null);
          }}
          onConfirm={() => {
            setProblem(null);
            remove(actionForm({ waitlist_id: removing.row.id }));
          }}
          title={t("removeTitle", { name: removing.row.customer_name })}
          description={t("removeText")}
          confirmLabel={t("removeConfirm")}
          cancelLabel={t("keep")}
        >
          <ProblemAlert>{removing.open ? problem?.text : null}</ProblemAlert>
        </ConfirmDialog>
      )}
    </main>
  );
}
