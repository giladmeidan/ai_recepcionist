"use client";

import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Alert, Badge, buttonVariants, Card, cn } from "@aibos/ui";
import type { SwitchProblem } from "../business/diary-switch";
import { clockOf, localDay } from "../business/diary-time";
import { diaryDraftPath, integrationsPath, staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { WRAPS } from "./diary-draft-make";

// What both directions of the switch share (T354): how an appointment is named, the card beside the work that says what
// changes afterwards, and the words for what went wrong.

export const LINK =
  "inline-flex min-h-11 items-center text-sm font-medium text-brand underline underline-offset-2 hover:text-brand-hover";

export function useHref() {
  const locale = useLocale();
  return (path: string) => getPathname({ href: path, locale });
}

// "א׳ 3.1, 10:00", by the business's clock.
export function useStart(timeZone: string) {
  const t = useTranslations("Diary.switch");
  const format = useFormatter();
  return (iso: string) =>
    t("when", {
      day: format.dateTime(new Date(`${localDay(iso, timeZone)}T12:00:00Z`), {
        weekday: "short",
        day: "numeric",
        month: "numeric",
        timeZone: "UTC",
      }),
      time: clockOf(iso, timeZone),
    });
}

type Named = {
  customer_name: string;
  service_name: string;
  starts_at: string;
  person?: string;
  // What the last press changed about it.
  mark?: Mark;
};
export type Mark = "fresh" | "moved" | null;

// Appointments that only have to be read: when, who, what and, where it is known, with whom.
export function NameList({
  rows,
  timeZone,
  ...props
}: { rows: (Named & { key: string })[]; timeZone: string } & React.ComponentProps<"ul">) {
  const t = useTranslations("Diary.switch");
  const start = useStart(timeZone);
  return (
    <ul className="flex flex-col gap-2 text-sm" {...props}>
      {rows.map((one) => (
        <li key={one.key} className="flex flex-wrap gap-x-3">
          <span className="whitespace-nowrap tabular-nums">{start(one.starts_at)}</span>
          <bdi className="font-medium">{one.customer_name}</bdi>
          <span className="text-muted-foreground">
            <bdi>{one.service_name}</bdi>
            {one.person ? <> {t("with", { person: one.person })}</> : null}
          </span>
          <NewBadge kind={one.mark ?? null} />
        </li>
      ))}
    </ul>
  );
}

// A group of them under its own heading, or nothing when there are none.
export function NamedCard({
  title,
  text,
  name,
  children,
}: {
  title: string;
  text: string;
  name: string;
  children: React.ReactNode;
}) {
  return (
    <Card className="flex flex-col gap-3" data-group={name}>
      <h2 className="text-h3 text-foreground">{title}</h2>
      <p className="text-sm text-muted-foreground">{text}</p>
      {children}
    </Card>
  );
}

// What there is to read and choose, what is different afterwards, and then the part with the press, in this order for a
// phone and a screen reader. From `lg` the middle one stands beside the two others. A page with nothing in the first part
// has no gap in its place, and a long middle card does not push the two apart.
export function WithAside({
  title,
  points,
  action,
  children,
}: {
  title: string;
  points: string[];
  action: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:grid-rows-[auto_1fr] lg:gap-y-0">
      <div className="flex min-w-0 flex-col gap-4 empty:hidden lg:col-start-1 lg:row-start-1 lg:pb-4">
        {children}
      </div>
      <Card className="flex flex-col gap-3 lg:col-start-2 lg:row-span-2 lg:row-start-1" data-after>
        <h2 className="text-h3 text-foreground">{title}</h2>
        <ul className="flex list-disc flex-col gap-2 ps-5 text-sm">
          {points.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
      </Card>
      <div className="flex min-w-0 flex-col gap-4 lg:col-start-1 lg:row-start-2" data-action>
        {action}
      </div>
    </div>
  );
}

export function LinkButton({
  path,
  variant = "secondary",
  children,
}: {
  path: string;
  variant?: "primary" | "secondary";
  children: React.ReactNode;
}) {
  const href = useHref();
  return (
    <a href={href(path)} className={cn(buttonVariants({ variant }), WRAPS)}>
      {children}
    </a>
  );
}

export function NewBadge({ kind }: { kind: Mark }) {
  const t = useTranslations("Diary.switch");
  return kind === null ? null : <Badge tone="brand">{t(kind)}</Badge>;
}

// Something to say about the last press, or about what could not be read. `lost`: there was no answer, the state was read
// again, and nothing had changed. `elsewhere`: it changed, but not by this press.
export type Notice =
  | { kind: "lost"; about: "own" | "google" | "stay" }
  | { kind: "elsewhere" }
  | { kind: "problem"; problem: SwitchProblem };

export function SwitchNotice({
  businessId,
  notice,
  listed = [],
  googleRead = true,
}: {
  businessId: string;
  notice: Notice;
  // The ids on the page: an appointment that is refused and not among them is in our diary already.
  listed?: string[];
  // False: no Google is connected, so nothing is said of booking there.
  googleRead?: boolean;
}) {
  const t = useTranslations("Diary.switch.problems");
  const item = useTranslations("Diary.draft");
  const mode = useTranslations("Diary.mode");
  const href = useHref();
  const box = (text: string, more: React.ReactNode = null) => (
    <Alert
      tone="danger"
      data-notice={notice.kind === "problem" ? notice.problem.status : notice.kind}
    >
      <p>{text}</p>
      {more}
    </Alert>
  );
  const link = (path: string, text: string) => (
    <a href={href(path)} className={LINK}>
      {text}
    </a>
  );
  if (notice.kind === "lost") {
    return box(
      t(notice.about === "own" && !googleRead ? "lost.ownNoGoogle" : `lost.${notice.about}`),
    );
  }
  if (notice.kind === "elsewhere") return box(t("elsewhere"));
  const { problem } = notice;
  switch (problem.status) {
    case "unavailable":
      return box(t("lostUnknown"));
    case "unchecked":
      return box(
        t(problem.items.length > 0 ? "unchecked" : "uncheckedNone"),
        <>
          <ul className="list-disc ps-5">
            {problem.items.map(({ id, kind, name }) => (
              <li key={id}>{item(`label.${kind}`, { name: name ?? "" })}</li>
            ))}
          </ul>
          {link(diaryDraftPath(businessId), mode("toDraft"))}
        </>,
      );
    case "refused": {
      const { reason, ids } = problem;
      if (reason === "no_team") {
        return box(t("reason.no_team"), link(staffPath(businessId), t("toTeam")));
      }
      if (reason === "google_unreadable") {
        return box(
          t("reason.google_unreadable"),
          link(integrationsPath(businessId), t("toIntegrations")),
        );
      }
      const here = reason === "same_hour" && ids.some((id) => !listed.includes(id));
      return box(t(here ? "reason.same_hour_here" : `reason.${reason}`));
    }
    default:
      return box(t(problem.status));
  }
}
