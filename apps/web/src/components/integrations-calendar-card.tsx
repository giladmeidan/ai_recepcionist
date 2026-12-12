"use client";

import { startTransition, useActionState, useState } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Alert, Badge, Button, Card, CheckIcon, ConfirmDialog, StrokeIcon } from "@aibos/ui";
import type { CalendarCard as CalendarCardView } from "../api/integrations";
import type { Notice } from "../business/calendar-callback";
import {
  checkCalendarAction,
  connectCalendarAction,
  disconnectCalendarAction,
  type CalendarActionState,
} from "../business/integrations-actions";
import { orUnavailable } from "../business/or-unavailable";

// The Google Calendar card of "חיבורים" (T303, the design's Integrations card): what is connected (the account's
// address and "יומן ראשי"), its status, what she can do with it and what is not supported, that each event carries
// the service and the customer's name, and the last check. Four states: connected, needs reconnect ("חיבור מחדש"),
// not connected ("חיבור ל-Google") and not set up on this machine (no button). The notice a connect lands with is
// at the top. The owner and an administrator have the buttons; an operator and a viewer read it.
//
// The connect is a form whose server action redirects the browser to Google (a 303, and only to Google). The check
// and the disconnect stay here: the page is drawn again and a status line says what happened. The disconnect asks
// first, in a dialog that cannot be dismissed (Escape included) while it runs.

const START: CalendarActionState = { status: "idle" };
const unavailable = (): CalendarActionState => ({ status: "unavailable" });
const connect = orUnavailable(connectCalendarAction, unavailable);
const check = orUnavailable(checkCalendarAction, unavailable);
const disconnect = orUnavailable(disconnectCalendarAction, unavailable);

// What she can do with a connected calendar (IN-2, BB-7), and what she cannot.
const CAPABILITIES = ["check_availability", "create_booking"] as const;
const GOOD_NOTICES: readonly Notice[] = ["connected", "reconnected"];

type State = "connected" | "needs_reconnect" | "not_connected" | "not_set_up";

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

export function CalendarCard({
  businessId,
  timeZone,
  manage,
  configured,
  card,
  notice,
}: {
  businessId: string;
  timeZone: string;
  // The owner or an administrator: the buttons. Anyone else reads the card.
  manage: boolean;
  configured: boolean;
  card: CalendarCardView | null;
  notice: Notice | null;
}) {
  const t = useTranslations("Integrations.calendar");
  const format = useFormatter();
  const locale = useLocale();
  const [connected, connectAction, connecting] = useActionState(connect, START);
  const [checked, checkAction, checking] = useActionState(check, START);
  const [gone, disconnectAction, disconnecting] = useActionState(disconnect, START);
  const [asking, setAsking] = useState(false);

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

  const state: State = card === null ? (configured ? "not_connected" : "not_set_up") : card.status;
  const when = (iso: string) =>
    format.dateTime(new Date(iso), { dateStyle: "medium", timeStyle: "short", timeZone });
  const busy = connecting || checking || disconnecting;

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
    <Card className="flex flex-col gap-4" data-calendar-state={state}>
      <div className="flex flex-wrap items-start gap-3">
        <span
          aria-hidden="true"
          className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted text-sm font-semibold text-foreground"
        >
          {t("mark")}
        </span>
        <div className="flex min-w-0 flex-[1_1_14rem] flex-col">
          <h2 className="text-h3 text-foreground">{t("name")}</h2>
          {card !== null && (
            // The address whole where it fits, "יומן ראשי" after it or on the next line; on a phone the pill goes under the name.
            <p className="flex flex-wrap gap-x-1 text-small text-muted-foreground">
              {card.account_email ? (
                <>
                  <bdi dir="ltr" className="max-w-full break-all">
                    {card.account_email}
                  </bdi>
                  <span aria-hidden="true">·</span>
                </>
              ) : null}
              <span>{t("primary")}</span>
            </p>
          )}
        </div>
        {pill}
      </div>

      {notice !== null && (
        <Alert
          tone={GOOD_NOTICES.includes(notice) ? "success" : "warning"}
          title={t(`notices.${notice}.title`)}
          data-notice={notice}
        >
          <p>{t(`notices.${notice}.text`)}</p>
        </Alert>
      )}

      {state !== "connected" && (
        <p className="text-sm text-muted-foreground" data-state-text>
          {t(`stateText.${state}`)}
        </p>
      )}
      {card !== null && !configured && (
        <p className="text-sm text-muted-foreground">{t("stateText.not_set_up")}</p>
      )}

      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-medium text-foreground">{t("canTitle")}</h3>
        <ul className="flex flex-col gap-1.5 text-sm">
          {CAPABILITIES.map((capability) => (
            <li key={capability} className="flex items-center gap-2">
              <CheckIcon className="size-3.5 text-brand" />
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
              ? t("lastCheckAt", {
                  date: when(card.last_checked_at),
                  result: t(`checkResult.${card.last_check_code ?? "ok"}`),
                })
              : t("neverChecked")}
          </dd>
        </dl>
      )}

      {manage ? (
        <div className="flex flex-wrap items-center gap-2">
          {state === "not_connected" && connectForm(t("connect"))}
          {state === "needs_reconnect" && configured && connectForm(t("reconnect"))}
          {state === "connected" && configured && (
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

      <p
        role="status"
        className={message === null ? "sr-only" : bad ? "text-sm text-destructive" : "text-sm"}
        data-result={said.status}
      >
        {message}
      </p>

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
        description={t("dialog.description")}
        confirmLabel={t("dialog.confirm")}
        cancelLabel={t("dialog.cancel")}
        tone="destructive"
        loading={disconnecting}
      />
    </Card>
  );
}
