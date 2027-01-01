"use client";

import { startTransition, useActionState, useEffect, useRef, useState } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Badge,
  Button,
  Card,
  CheckIcon,
  ConfirmDialog,
  FieldHint,
  Input,
  Label,
  StrokeIcon,
} from "@aibos/ui";
import type { WhatsappNumber } from "../api/whatsapp";
import {
  checkWhatsappAction,
  connectWhatsappAction,
  disconnectWhatsappAction,
  type WhatsappActionState,
} from "../business/whatsapp-actions";
import { orUnavailable } from "../business/or-unavailable";
import { formatPhone } from "../business/phone-format";

// The WhatsApp card of "חיבורים" (T318), beside the calendar's and after its pattern: the business's own number (the
// number as it is written, the verified name Meta shows, the last check), what she does there and what she does not,
// and "בדיקת חיבור", "חיבור מחדש" and "ניתוק". Four states: connected, needs reconnect, not connected (a form: the
// number's id and the access token) and not set up on this machine (no form). The owner and an administrator have the
// form and the buttons; an operator and a viewer read it.
//
// THE TOKEN is a password field that is never filled in: not from the page (the API never sends it), not from the
// browser (`new-password`), and not from what was typed before (React empties a form's fields when its action ends,
// whatever the answer). Only the number's id is kept, so a refusal does not make the owner type it again.
//
// The simulator's connection (local only) is never shown here as the salon's number: the page gets `whatsapp` null for
// it, and the card is "not connected".

const START: WhatsappActionState = { status: "idle" };
const unavailable = (): WhatsappActionState => ({ status: "unavailable" });
const connect = orUnavailable(connectWhatsappAction, unavailable);
const check = orUnavailable(checkWhatsappAction, unavailable);
const disconnect = orUnavailable(disconnectWhatsappAction, unavailable);

// What she does on WhatsApp, and what she does not (IN-6, ADR-031).
const CAPABILITIES = ["text", "buttons", "lists", "booking"] as const;
const LIMITS = ["voice", "after24", "appReplies"] as const;

type State = "connected" | "needs_reconnect" | "not_connected" | "not_set_up";

function LaterIcon({ className }: { className?: string }) {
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

// An answer takes the focus, so a keyboard or screen-reader user lands on it and a phone user's view follows it (the
// button that was pressed is disabled while the action runs, and on a success its form is gone). A disconnect has its
// own place for it, the card's heading: its button is gone too.
export const takesFocus = (said: WhatsappActionState) =>
  said.status !== "idle" && said.status !== "disconnected";

// What the last connect, check or disconnect came to: a success is a status (polite), a failure an alert (read at
// once). Both regions are always in the page, empty until filled, so a screen reader announces the message.
export function WhatsappResult({ said }: { said: WhatsappActionState }) {
  const t = useTranslations("Integrations.whatsapp");
  const message =
    said.status === "idle"
      ? null
      : said.status === "connect"
        ? t(`result.connect.${said.outcome}`)
        : said.status === "checked"
          ? t(`result.checked.${said.code}`)
          : t(`result.${said.status}`);
  const bad =
    said.status === "connect"
      ? !["connected", "reconnected"].includes(said.outcome)
      : said.status === "checked"
        ? said.code !== "ok"
        : !["idle", "disconnected"].includes(said.status);
  const region = (role: "status" | "alert", shown: boolean) => (
    <p
      role={role}
      tabIndex={shown ? -1 : undefined}
      className={shown ? (bad ? "text-sm text-destructive" : "text-sm") : "sr-only"}
      data-result={shown ? (said.status === "connect" ? said.outcome : said.status) : undefined}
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

export function WhatsappCard({
  businessId,
  timeZone,
  manage,
  configured,
  card,
  wide = false,
}: {
  businessId: string;
  timeZone: string;
  // The owner or an administrator: the form and the buttons. Anyone else reads the card.
  manage: boolean;
  configured: boolean;
  card: WhatsappNumber | null;
  // Across the page, under the choice of a calendar (T390): what she does and does not do stand side by side.
  wide?: boolean;
}) {
  const t = useTranslations("Integrations.whatsapp");
  const format = useFormatter();
  const locale = useLocale();
  const [connected, connectAction, connecting] = useActionState(connect, START);
  const [checked, checkAction, checking] = useActionState(check, START);
  const [gone, disconnectAction, disconnecting] = useActionState(disconnect, START);
  const [asking, setAsking] = useState(false);
  // "החלפת אסימון": a connected number can be given a new token without being disconnected first.
  const [replacing, setReplacing] = useState(false);
  const [numberId, setNumberId] = useState(card?.phone_number_id ?? "");
  const heading = useRef<HTMLHeadingElement>(null);
  const result = useRef<HTMLDivElement>(null);

  // An answer of the disconnect closes the dialog; the result is said under the buttons.
  const [answered, setAnswered] = useState(gone);
  if (answered !== gone) {
    setAnswered(gone);
    if (gone.status !== "idle") setAsking(false);
  }
  // The latest answer of the three is the one said.
  const [said, setSaid] = useState<WhatsappActionState>(START);
  const [seen, setSeen] = useState({ connected, checked, gone });
  if (seen.connected !== connected || seen.checked !== checked || seen.gone !== gone) {
    setSeen({ connected, checked, gone });
    setSaid(connected !== seen.connected ? connected : checked !== seen.checked ? checked : gone);
  }

  // A token that was replaced closes its form.
  const [replaced, setReplaced] = useState(connected);
  if (replaced !== connected) {
    setReplaced(connected);
    if (connected.status === "connect" && connected.outcome === "reconnected") setReplacing(false);
  }

  // After a disconnect the button that had the focus is gone: the focus goes to the card's heading. Any other answer
  // takes the focus itself.
  useEffect(() => {
    if (said.status === "disconnected") heading.current?.focus();
    else if (takesFocus(said)) result.current?.querySelector<HTMLElement>("[data-result]")?.focus();
  }, [said]);

  const state: State = card === null ? (configured ? "not_connected" : "not_set_up") : card.status;
  const when = (iso: string) =>
    format.dateTime(new Date(iso), { dateStyle: "medium", timeStyle: "short", timeZone });
  // Under "איפה הלקוחות כותבים" the card is one level down.
  const Title = wide ? "h3" : "h2";
  const Sub = wide ? "h4" : "h3";
  const busy = connecting || checking || disconnecting;
  // She answers only on a connected number that this machine can reach.
  const available = state === "connected" && configured;
  const stateText = !configured
    ? t("stateText.not_set_up")
    : state === "not_connected" && !manage
      ? t("stateText.not_connected_read")
      : t(`stateText.${state}`);
  // The form: a number not connected yet, or one that needs a new token, or a connected one whose token the owner
  // chose to replace. Not where connecting cannot work. On a number that exists its id is fixed.
  const form =
    manage &&
    configured &&
    (state === "not_connected" ||
      state === "needs_reconnect" ||
      (state === "connected" && replacing));
  const fixed = card !== null;
  // The actions under the form: only what there is to press.
  const canCheck = manage && available;
  const canReplace = manage && available;
  const canDisconnect = manage && card !== null;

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

  const shown = card?.display_phone_number ? formatPhone(card.display_phone_number) : null;

  return (
    <Card className="flex flex-col gap-4" data-whatsapp-state={state}>
      <div className="flex items-start gap-3">
        {/* The brand's own file, unchanged and undecorated (docs/references/connector-logos.md): a plain image, as in google-button.tsx. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src="/whatsapp-glyph.svg"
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
            // The name Meta shows for the number, then the number; the number reads left to right inside the page.
            // On two lines (no separator to be left dangling when they do not fit one).
            <p className="flex flex-col text-small text-muted-foreground" data-number>
              {card.verified_name ? (
                <span className="min-w-0 break-words">{card.verified_name}</span>
              ) : null}
              {shown ? (
                <bdi dir="ltr" className="self-start whitespace-nowrap">
                  {shown}
                </bdi>
              ) : card.verified_name ? null : (
                <bdi dir="ltr">{card.phone_number_id}</bdi>
              )}
            </p>
          )}
        </div>
        <span className="shrink-0">{pill}</span>
      </div>

      {stateText !== null && (
        <p className="text-sm text-muted-foreground" data-state-text>
          {stateText}
        </p>
      )}

      <div
        className={wide ? "grid gap-4 md:grid-cols-2" : "flex flex-col gap-3"}
        data-capabilities={available ? "now" : "later"}
      >
        <div className="flex flex-col gap-2">
          <Sub className="text-sm font-medium text-foreground">
            {t(available ? "canTitle" : "canTitleLater")}
          </Sub>
          <ul className="flex flex-col gap-1.5 text-sm">
            {CAPABILITIES.map((capability) => (
              <li
                key={capability}
                className={
                  available
                    ? "flex items-start gap-2"
                    : "flex items-start gap-2 text-muted-foreground"
                }
              >
                {available ? (
                  <CheckIcon className="mt-0.5 size-3.5 shrink-0 text-brand" />
                ) : (
                  <LaterIcon className="mt-0.5 size-3.5 shrink-0" />
                )}
                {t(`can.${capability}`)}
              </li>
            ))}
          </ul>
        </div>
        <div className="flex flex-col gap-2">
          <Sub className="flex flex-wrap items-center gap-2 text-sm font-medium text-foreground">
            {t("cannotTitle")}
            <Badge tone="neutral">{t("notSupported")}</Badge>
          </Sub>
          <ul className="flex flex-col gap-1.5 text-sm text-muted-foreground">
            {LIMITS.map((limit) => (
              <li key={limit} className="flex items-start gap-2">
                <CrossIcon className="mt-0.5 size-3.5 shrink-0" />
                {t(`cannot.${limit}`)}
              </li>
            ))}
          </ul>
        </div>
      </div>

      {card !== null && (
        <dl className="grid gap-1 text-small text-muted-foreground sm:grid-cols-[auto_1fr] sm:gap-x-3">
          {!form && (
            <>
              <dt>{t("numberId")}</dt>
              <dd className="text-foreground">
                <bdi dir="ltr">{card.phone_number_id}</bdi>
              </dd>
            </>
          )}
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

      {form && (
        <form
          action={connectAction}
          className="flex max-w-lg flex-col gap-3"
          autoComplete="off"
          noValidate
        >
          <Hidden businessId={businessId} />
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="whatsapp-number-id">{t("form.numberId")}</Label>
            <Input
              id="whatsapp-number-id"
              name="phone_number_id"
              inputMode="numeric"
              autoComplete="off"
              dir="ltr"
              required
              maxLength={32}
              pattern="[0-9]{1,32}"
              value={card !== null ? card.phone_number_id : numberId}
              onChange={(event) => setNumberId(event.target.value)}
              // A number that exists is reconnected as it is: another number is a disconnect and a new connect.
              readOnly={fixed}
              disabled={busy}
              aria-describedby="whatsapp-number-id-hint"
            />
            <FieldHint id="whatsapp-number-id-hint">
              {t(fixed ? "form.numberIdFixed" : "form.numberIdHint")}
            </FieldHint>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="whatsapp-token">{t("form.token")}</Label>
            <Input
              id="whatsapp-token"
              name="access_token"
              type="password"
              autoComplete="new-password"
              autoCapitalize="off"
              spellCheck={false}
              dir="ltr"
              required
              maxLength={4096}
              disabled={busy}
              aria-describedby="whatsapp-token-hint"
            />
            <FieldHint id="whatsapp-token-hint">{t("form.tokenHint")}</FieldHint>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" loading={connecting} disabled={busy}>
              {t(state === "not_connected" ? "connect" : "reconnect")}
            </Button>
            {state === "connected" && (
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                onClick={() => setReplacing(false)}
              >
                {t("dialog.cancel")}
              </Button>
            )}
          </div>
        </form>
      )}

      {/* The answer, right under the form's button (or the buttons' row when there is no form), where the owner is looking. */}
      <div ref={result} className="flex flex-col gap-1">
        <WhatsappResult said={said} />
      </div>

      {manage ? (
        (canCheck || canReplace || canDisconnect) && (
          <div className="flex flex-wrap items-center gap-2">
            {canCheck && (
              <form action={checkAction}>
                <Hidden businessId={businessId} />
                <Button type="submit" variant="secondary" loading={checking} disabled={busy}>
                  <RefreshIcon />
                  {t("check")}
                </Button>
              </form>
            )}
            {canReplace && !replacing && (
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                aria-expanded={false}
                onClick={() => setReplacing(true)}
              >
                {t("replaceToken")}
              </Button>
            )}
            {canDisconnect && (
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                onClick={() => setAsking(true)}
              >
                {t("disconnect")}
              </Button>
            )}
          </div>
        )
      ) : (
        <p className="text-small text-muted-foreground" data-read-only>
          {t("readOnly")}
        </p>
      )}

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

// The card's own error: the WhatsApp read failed, the calendar's card is still there.
export function WhatsappLoadError({ wide = false }: { wide?: boolean }) {
  const t = useTranslations("Integrations.whatsapp");
  const Title = wide ? "h3" : "h2";
  return (
    <Card className="flex flex-col gap-2" data-whatsapp-state="error">
      <div className="flex items-center gap-3">
        {/* The brand's own file, unchanged and undecorated (docs/references/connector-logos.md): a plain image, as in google-button.tsx. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src="/whatsapp-glyph.svg"
          alt=""
          width={32}
          height={32}
          aria-hidden="true"
          className="shrink-0"
        />
        <Title className="text-h3 text-foreground">{t("name")}</Title>
      </div>
      <Alert tone="warning" title={t("loadError.title")}>
        <p>{t("loadError.text")}</p>
      </Alert>
    </Card>
  );
}
