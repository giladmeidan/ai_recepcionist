"use client";

import { startTransition, useActionState, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Alert, Badge, Button, Card, CheckIcon, cn, ConfirmDialog, StrokeIcon } from "@aibos/ui";
import type { CalendarCard as CalendarCardView } from "../api/integrations";
import type { Notice } from "../business/calendar-callback";
import { NOTICE_PARAM } from "../business/calendar-return";
import {
  checkCalendarAction,
  connectCalendarAction,
  disconnectCalendarAction,
  type CalendarActionState,
} from "../business/integrations-actions";
import { orUnavailable } from "../business/or-unavailable";

// The Google Calendar card of "חיבורים" (T303, the design's Integrations card): what is connected (the account's
// address and "יומן ראשי"), its status, what she can do with it and what is not supported, that each event carries
// the service and the customer's name, with the customer's phone in its description (T328), and the last check.
// Four states: connected, needs reconnect ("חיבור מחדש"),
// not connected ("חיבור ל-Google") and not set up on this machine (no button). The notice a connect lands with is
// at the top. The owner and an administrator have the buttons; an operator and a viewer read it.
//
// The connect is a form whose server action redirects the browser to Google (a 303, and only to Google). The check
// and the disconnect stay here: the page is drawn again and a line says what happened (a status, or an alert for a
// failure). The disconnect asks first, in a dialog that cannot be dismissed (Escape included) while it runs; after
// it the focus goes to the card's heading. The notice is taken out of the address once shown (a reload or a later
// visit does not show it again) and is hidden as soon as the owner does something else here.

const START: CalendarActionState = { status: "idle" };
const unavailable = (): CalendarActionState => ({ status: "unavailable" });
const connect = orUnavailable(connectCalendarAction, unavailable);
const check = orUnavailable(checkCalendarAction, unavailable);
const disconnect = orUnavailable(disconnectCalendarAction, unavailable);

// What she can do with a connected calendar (IN-2, BB-7), and what she cannot.
const CAPABILITIES = ["check_availability", "create_booking"] as const;
const GOOD_NOTICES: readonly Notice[] = ["connected", "reconnected"];

type State = "connected" | "needs_reconnect" | "not_connected" | "not_set_up";

// A capability she does not have now (not connected, needs a reconnect, not set up here): an empty circle.
export function LaterIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <circle cx="8" cy="8" r="5" />
    </StrokeIcon>
  );
}

function CrossIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M4 4l8 8M12 4l-8 8" />
    </StrokeIcon>
  );
}

// "בדיקת חיבור": an arrow round, as the design's.
function RefreshIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M3 8a5 5 0 1 0 1.5-3.5M3 2v3h3" />
    </StrokeIcon>
  );
}

function Hidden({ businessId }: { businessId: string }) {
  const locale = useLocale();
  return (
    <>
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
    </>
  );
}

// What the last check, connect or disconnect came to: a success is a status (polite), a failure an alert (read at
// once). Both regions are always in the page, empty until filled, so a screen reader announces the message.
export function ActionResult({ said }: { said: CalendarActionState }) {
  const t = useTranslations("Integrations.calendar");
  const message =
    said.status === "idle"
      ? null
      : said.status === "checked"
        ? t(`result.checked.${said.code}`)
        : said.status === "disconnected"
          ? t(said.revoked ? "result.disconnected" : "result.disconnectedNotRevoked")
          : t(`result.${said.status}`);
  const bad =
    said.status === "checked"
      ? said.code !== "ok"
      : !["idle", "disconnected"].includes(said.status);
  const region = (role: "status" | "alert", shown: boolean) => (
    <p
      role={role}
      className={shown ? (bad ? "text-sm text-destructive" : "text-sm") : "sr-only"}
      data-result={shown ? said.status : undefined}
    >
      {shown ? message : null}
    </p>
  );
  return (
    <>
      {region("status", message !== null && !bad)}
      {region("alert", message !== null && bad)}
    </>
  );
}

// The strip at the top of a card of the choice: whether the appointments are booked here. Google may be the one chosen
// and still not work (`waiting`): then it is a warning, because she books nowhere. So are the two sides of a copy back to
// Google that has not finished (T354): `copying` on Google's card, `paused` on ours.
export function UseBand({
  use,
  warning = null,
}: {
  use: "here" | "other";
  warning?: "waiting" | "unreachable" | "copying" | "paused" | null;
}) {
  const t = useTranslations("Diary.mode.use");
  const tone = warning ?? use;
  return (
    <p
      className={cn(
        "-mx-5 flex min-h-10 items-center gap-2 border-b border-border px-5 text-sm font-medium",
        {
          here: "bg-accent text-accent-foreground",
          waiting: "bg-warning-soft text-warning",
          unreachable: "bg-warning-soft text-warning",
          copying: "bg-warning-soft text-warning",
          paused: "bg-warning-soft text-warning",
          other: "bg-secondary text-muted-foreground",
        }[tone],
      )}
      data-use={tone}
    >
      {tone === "here" && <CheckIcon className="size-3.5" />}
      {t(tone)}
    </p>
  );
}

export function CalendarCard({
  businessId,
  timeZone,
  manage,
  configured,
  card,
  notice,
  use = null,
  switcher = null,
  pause = null,
}: {
  businessId: string;
  timeZone: string;
  // The owner or an administrator: the buttons. Anyone else reads the card.
  manage: boolean;
  configured: boolean;
  card: CalendarCardView | null;
  notice: Notice | null;
  // Beside our own diary (T390): "here", appointments are booked in Google; "other", in our diary;
  // "unknown", it could not be read. Null: no choice is shown.
  use?: "here" | "other" | "unknown" | null;
  // The link to the page that moves the bookings back to Google, and that this has started and not finished (T354).
  switcher?: React.ReactNode;
  pause?: "copying" | null;
}) {
  const t = useTranslations("Integrations.calendar");
  const format = useFormatter();
  const locale = useLocale();
  const [connected, connectAction, connecting] = useActionState(connect, START);
  const [checked, checkAction, checking] = useActionState(check, START);
  const [gone, disconnectAction, disconnecting] = useActionState(disconnect, START);
  const [asking, setAsking] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const router = useRouter();
  // The notice the page was opened with, kept here: the address loses it below, and the page drawn again without it
  // must not take it away while it is still being read.
  const [kept] = useState(notice);

  // An answer of the disconnect closes the dialog; the result is said under the buttons.
  const [answered, setAnswered] = useState(gone);
  if (answered !== gone) {
    setAnswered(gone);
    if (gone.status !== "idle") setAsking(false);
  }
  // The latest answer of the three is the one said.
  const [said, setSaid] = useState<CalendarActionState>(START);
  const [seen, setSeen] = useState({ connected, checked, gone });
  if (seen.connected !== connected || seen.checked !== checked || seen.gone !== gone) {
    setSeen({ connected, checked, gone });
    setSaid(connected !== seen.connected ? connected : checked !== seen.checked ? checked : gone);
  }

  // The notice is said once: out of the address through the router (a `history.replaceState` alone is undone by the
  // router at the next server action or refresh), so a reload, the "refresh" the `unavailable` notice asks for, or a
  // link copied from here does not bring it back.
  useEffect(() => {
    if (kept === null) return;
    const url = new URL(window.location.href);
    if (!url.searchParams.has(NOTICE_PARAM)) return;
    url.searchParams.delete(NOTICE_PARAM);
    router.replace(`${url.pathname}${url.search}`, { scroll: false });
  }, [kept, router]);

  // After a disconnect the button that had the focus is gone: the focus goes to the card's heading.
  useEffect(() => {
    if (gone.status === "disconnected") heading.current?.focus();
  }, [gone]);

  const state: State = card === null ? (configured ? "not_connected" : "not_set_up") : card.status;
  const when = (iso: string) =>
    format.dateTime(new Date(iso), { dateStyle: "medium", timeStyle: "short", timeZone });
  // Under "היומן לתורים" the card is one level down.
  const band = use === "here" || use === "other" ? use : null;
  const Title = use === null ? "h2" : "h3";
  const Sub = use === null ? "h3" : "h4";
  const busy = connecting || checking || disconnecting;
  // She checks free times and books only with a connected calendar that this machine can reach.
  const reachable = state === "connected" && configured;
  const available = reachable && (use === null || use === "here");
  // Shown until the owner does anything else here.
  const shownNotice = said.status === "idle" && !busy ? kept : null;
  // One paragraph for the state: "not set up here" wins over what the connection says; someone who cannot connect
  // is told the fact, not asked to connect.
  const stateText = !configured
    ? t("stateText.not_set_up")
    : state === "connected"
      ? null
      : state === "not_connected" && !manage
        ? t("stateText.not_connected_read")
        : use === "other" && state !== "not_set_up"
          ? t(`unusedText.${state}`)
          : // Which calendar is used could not be read: only what is true either way.
            use === "unknown" && state === "needs_reconnect"
            ? t("result.checked.invalid_grant")
            : use === "unknown" && state === "not_connected"
              ? t("stateText.not_connected_read")
              : t(`stateText.${state}`);
  const [local, domain] = card?.account_email ? splitAddress(card.account_email) : [null, null];

  const pill = {
    connected: (
      <Badge tone="success" check>
        {t("status.connected")}
      </Badge>
    ),
    needs_reconnect: <Badge tone="danger">{t("status.needs_reconnect")}</Badge>,
    not_connected: <Badge tone="neutral">{t("status.not_connected")}</Badge>,
    not_set_up: <Badge tone="neutral">{t("status.not_set_up")}</Badge>,
  }[state];

  const connectForm = (label: string) => (
    <form action={connectAction}>
      <Hidden businessId={businessId} />
      <Button type="submit" variant="primary" loading={connecting} disabled={busy}>
        {label}
      </Button>
    </form>
  );

  return (
    <Card
      className={cn(
        "flex flex-col gap-4",
        band !== null && "overflow-hidden pt-0",
        use === "here" && (reachable ? "border-brand" : "border-warning/50"),
      )}
      data-calendar-state={state}
    >
      {band !== null && (
        <UseBand
          use={band}
          warning={
            band === "other" ? pause : reachable ? null : configured ? "waiting" : "unreachable"
          }
        />
      )}
      {/* The pill stays at the end of the title row, as in the design; the name and the address wrap instead. */}
      <div className="flex items-start gap-3">
        {/* The brand's own file, unchanged and undecorated (docs/references/connector-logos.md): a plain image, as in google-button.tsx. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src="/google-calendar.png"
          alt=""
          width={32}
          height={32}
          aria-hidden="true"
          className="shrink-0"
        />
        <div className="flex min-w-0 flex-1 flex-col">
          <Title ref={heading} tabIndex={-1} className="text-h3 text-foreground">
            {t("name")}
          </Title>
          {card !== null && (
            // The address, then "· יומן ראשי" after it or whole on the next line; an address that does not fit breaks
            // before its "@", never in the middle of a word.
            <p className="flex flex-wrap gap-x-1 text-small text-muted-foreground">
              {local !== null ? (
                // The page's direction aligns the lines; the address inside reads left to right.
                <span className="min-w-0 break-words">
                  <bdi dir="ltr">
                    {local}
                    <wbr />
                    {domain}
                  </bdi>
                </span>
              ) : null}
              <span className="whitespace-nowrap">
                {local !== null ? "· " : null}
                {t("primary")}
              </span>
            </p>
          )}
        </div>
        <span className="shrink-0">{pill}</span>
      </div>

      {shownNotice !== null && (
        <Alert
          tone={GOOD_NOTICES.includes(shownNotice) ? "success" : "warning"}
          title={t(`notices.${shownNotice}.title`)}
          data-notice={shownNotice}
        >
          {/* Connected while our diary is in use: nothing is booked in Google yet. */}
          {use === "other" && GOOD_NOTICES.includes(shownNotice) ? (
            <p>{t("unusedText.connected")}</p>
          ) : use === "unknown" && GOOD_NOTICES.includes(shownNotice) ? null : (
            <p>{t(`notices.${shownNotice}.text`)}</p>
          )}
        </Alert>
      )}

      {stateText !== null && (
        <p className="text-sm text-muted-foreground" data-state-text>
          {stateText}
        </p>
      )}

      <div className="flex flex-col gap-2" data-capabilities={available ? "now" : "later"}>
        <Sub className="text-sm font-medium text-foreground">
          {t(
            available
              ? "canTitle"
              : use === "other"
                ? "canTitleUnused"
                : use === "unknown"
                  ? "canTitleUnknown"
                  : "canTitleLater",
          )}
        </Sub>
        <ul className="flex flex-col gap-1.5 text-sm">
          {CAPABILITIES.map((capability) => (
            <li
              key={capability}
              className={
                available
                  ? "flex items-center gap-2"
                  : "flex items-center gap-2 text-muted-foreground"
              }
            >
              {available ? (
                <CheckIcon className="size-3.5 text-brand" />
              ) : (
                <LaterIcon className="size-3.5" />
              )}
              {t(`can.${capability}`)}
            </li>
          ))}
          <li className="flex flex-wrap items-center gap-2 text-muted-foreground">
            <CrossIcon className="size-3.5" />
            {t("cannot")}
            <Badge tone="neutral">{t("notSupported")}</Badge>
          </li>
        </ul>
        <p className="text-small text-muted-foreground">{t("events")}</p>
      </div>

      {card !== null && (
        <dl className="grid gap-1 text-small text-muted-foreground sm:grid-cols-[auto_1fr] sm:gap-x-3">
          <dt>{t("connectedAt")}</dt>
          <dd className="text-foreground">{when(card.connected_at)}</dd>
          <dt>{t("lastCheck")}</dt>
          <dd className="text-foreground" data-last-check>
            {card.last_checked_at
              ? // A calendar marked for reconnect after its last check (a booking met `invalid_grant`) does not
                // show that check's "תקין" beside the red pill: the time only.
                state === "needs_reconnect" && (card.last_check_code ?? "ok") === "ok"
                ? when(card.last_checked_at)
                : t("lastCheckAt", {
                    date: when(card.last_checked_at),
                    result: t(`checkResult.${card.last_check_code ?? "ok"}`),
                  })
              : t("neverChecked")}
          </dd>
        </dl>
      )}

      {manage ? (
        <div className="mt-auto flex flex-wrap items-center gap-2">
          {switcher}
          {state === "not_connected" && connectForm(t("connect"))}
          {state === "needs_reconnect" && configured && connectForm(t("reconnect"))}
          {reachable && (
            <form action={checkAction}>
              <Hidden businessId={businessId} />
              <Button type="submit" variant="secondary" loading={checking} disabled={busy}>
                <RefreshIcon />
                {t("check")}
              </Button>
            </form>
          )}
          {card !== null && (
            <Button type="button" variant="outline" disabled={busy} onClick={() => setAsking(true)}>
              {t("disconnect")}
            </Button>
          )}
        </div>
      ) : (
        <p className="text-small text-muted-foreground" data-read-only>
          {t("readOnly")}
        </p>
      )}

      <ActionResult said={said} />

      <ConfirmDialog
        open={asking}
        onCancel={() => setAsking(false)}
        onConfirm={() => {
          const data = new FormData();
          data.set("locale", locale);
          data.set("business", businessId);
          startTransition(() => disconnectAction(data));
        }}
        title={t("dialog.title")}
        description={t(
          use === "other"
            ? "dialog.descriptionUnused"
            : use === "unknown"
              ? "dialog.descriptionUnknown"
              : "dialog.description",
        )}
        confirmLabel={t("dialog.confirm")}
        cancelLabel={t("dialog.cancel")}
        tone="destructive"
        loading={disconnecting}
      />
    </Card>
  );
}

// "salon.test@example.com" as ["salon.test", "@example.com"]; an address with no "@" is all local.
function splitAddress(address: string): [string, string] {
  const at = address.lastIndexOf("@");
  return at <= 0 ? [address, ""] : [address.slice(0, at), address.slice(at)];
}
