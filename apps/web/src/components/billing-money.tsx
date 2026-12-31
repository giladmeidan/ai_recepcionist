import type * as React from "react";
import { useFormatter, useTranslations } from "next-intl";
import { Alert, Badge, Button, cn, type BadgeTone } from "@aibos/ui";
import type {
  CardAdding,
  CardView,
  LineView,
  PaymentView,
  PreviewView,
  StatementView,
} from "../api/billing";
import { CalendarIcon, CardIcon, DocumentIcon, DownloadIcon, PencilIcon } from "./billing-icons";
import { CARRY_FORWARD_REASON, METRIC_LABELS, day, lastDayBefore } from "./billing-labels";
import { BillingCard, CardHead } from "./billing-parts";
import { CardButton, type CardAction } from "./card-button";

// The money of "חיוב" (T455), for the owner and an administrator: what the current period would cost now (a
// preview: computed, never stored, nothing charged) and the closed statements (written once, never changed).
// Neither is an invoice, and the screen says so. The prices are invented until the real ones are set.
//
// Each card has its own state, so that one read failing never takes the page (or the details form) down:
//   preview     ok with null: no subscription yet; ok with a value; `unavailable`: the API's `billing_not_rateable`
//               (a price the catalog lost: the card says what to do); `error`: the read failed.
//   statements  ok (maybe empty) or `error`.
//   card        ok with null (none saved yet), ok with the card (its last four and expiry, never a token) or `error`;
//               with it, whether a card can be added here at all (T460).
//               Each statement also says where its payment stands (T457), read from its charges.
export type Money = {
  preview:
    { status: "ok"; preview: PreviewView | null } | { status: "unavailable" } | { status: "error" };
  statements: { status: "ok"; statements: StatementView[] } | { status: "error" };
  card: { status: "ok"; card: CardView | null; adding: CardAdding } | { status: "error" };
};

// What can be done about the card on this screen (T460): nothing where it could not be read, or with no payment
// provider (then the screen says to contact us, as before).
export function cardAction(money: Money | null | undefined): CardAction | null {
  if (money?.card.status !== "ok" || money.card.adding === "unavailable") return null;
  return money.card.card === null ? "add" : "replace";
}

// What needs the owner's attention: the statement whose payment is worst, and of the same state one with something
// to do before one whose new card is only waiting to be tried, then the newest (the list comes newest first). The
// alert at the top and the banner's next step both speak of it.
const ATTENTION = ["exhausted", "refused", "retrying", "held"] as const;
type Attention = (typeof ATTENTION)[number];

function problems(money: Money | null): StatementView[] {
  if (money?.statements.status !== "ok") return [];
  const rank = ({ payment }: StatementView) =>
    (ATTENTION as readonly string[]).indexOf(payment.state) * 2 + (payment.new_card ? 1 : 0);
  return money.statements.statements
    .filter((statement) => (ATTENTION as readonly string[]).includes(statement.payment.state))
    .sort((a, b) => rank(a) - rank(b));
}

const someStatement = (money: Money | null, holds: (payment: PaymentView) => boolean) =>
  money?.statements.status === "ok" &&
  money.statements.statements.some((statement) => holds(statement.payment));

// A payment is about to change on its own: the page draws itself again for a while (`CardNotice`).
export const settling = (money: Money) =>
  someStatement(money, (payment) => payment.new_card || payment.state === "checking");

export type NextStep =
  | "add"
  | "replace"
  | "contactCard"
  | "details"
  | "detailsExhausted"
  | "noTries"
  | "newCard"
  | "ourSide"
  | "checking";

// What the banner says to do about a subscription that is behind (T460): it follows the reason of the unpaid
// statement. Null where that is not known (no money on this screen, a read that failed): then no cause is claimed.
export function nextStep(money: Money | null): NextStep | null {
  const payment = problems(money)[0]?.payment;
  if (payment === undefined) {
    return someStatement(money, (one) => one.state === "checking") ? "checking" : null;
  }
  if (payment.no_tries_left) return "noTries";
  if (payment.new_card) return "newCard";
  if (payment.state === "refused" || payment.state === "held") return "ourSide";
  if (payment.reason === "billing_details_missing") {
    return payment.state === "exhausted" ? "detailsExhausted" : "details";
  }
  if (money?.card.status !== "ok") return null;
  return cardAction(money) ?? "contactCard";
}

const PAYMENT_TONES: Record<PaymentView["state"], BadgeTone> = {
  paid: "success",
  checking: "neutral",
  retrying: "warning",
  exhausted: "danger",
  refused: "danger",
  held: "warning",
  ready: "neutral",
  waiting: "neutral",
  nothing_to_charge: "neutral",
};

const REASONS = [
  "declined",
  "insufficient_funds",
  "expired_card",
  "invalid_token",
  "no_payment_method",
  "billing_details_missing",
  "payment_method_unreadable",
] as const;
type Reason = (typeof REASONS)[number];
const isReason = (code: string | null): code is Reason =>
  code !== null && (REASONS as readonly string[]).includes(code);

// The local calendar day ("2026-12-16") an instant falls on in a time zone, to compare with the API's local dates.
const localDay = (instant: Date, timeZone: string) =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(instant);

// The formatting the money cards share: dates, amounts, period ranges and the labels of a bill's lines.
function useMoneyFormat() {
  const t = useTranslations("Billing.money");
  const labels = useTranslations("Billing");
  const format = useFormatter();
  const date = (value: Date, zone: string) =>
    format.dateTime(value, { dateStyle: "medium", timeZone: zone });
  // A figure never wraps, and keeps its own direction inside Hebrew text. A credit (a minus) always shows its sign;
  // `signed` also shows a plus on a charge, for a line that can be either.
  const amount = (minor: number, currency: string, signed = false) => (
    <bdi dir="ltr" className="whitespace-nowrap tabular-nums">
      {format.number(minor / 100, {
        style: "currency",
        currency,
        signDisplay: signed ? "exceptZero" : "negative",
      })}
    </bdi>
  );
  const range = (first: string, endDay: string) =>
    labels("subscription.periodRange", {
      from: date(day(first), "UTC"),
      to: date(lastDayBefore(endDay), "UTC"),
    });
  const metric = (code: string) => {
    const label = METRIC_LABELS[code];
    return label ? labels(`usage.metrics.${label}`) : code;
  };
  const metricList = (codes: string[]) => format.list(codes.map(metric), { type: "conjunction" });
  const limits = (codes: string[]) =>
    codes.length > 0 && (
      <p className="text-small text-muted-foreground" data-limits>
        {t("preview.limits", { metrics: metricList(codes) })}
      </p>
    );
  // What a line is, in words: a price's own id is never shown (T459), its kind (a plan, an add-on) is.
  const lineLabel = (line: LineView) => {
    if (line.kind === "adjustment") {
      if (line.reason === CARRY_FORWARD_REASON) return t("lines.carryForward");
      // The owner's own words, in whatever script: isolated so they never reorder the figures around them.
      return line.reason === null || line.reason === "" ? (
        t("lines.adjustment")
      ) : (
        <bdi>{line.reason}</bdi>
      );
    }
    if (line.kind === "overage" || line.kind === "trial_overage") {
      return t(line.kind === "overage" ? "lines.overage" : "lines.trialOverage", {
        metric: metric(line.metric ?? ""),
        blocks: line.quantity,
      });
    }
    const what =
      line.price_id === null
        ? t("lines.unknownPrice")
        : labels(`subscription.kinds.${line.price_id.startsWith("addon.") ? "addon" : "plan"}`) +
          (line.quantity > 1 ? ` × ${line.quantity}` : "");
    return t(line.kind === "proration" ? "lines.proration" : "lines.base", { what });
  };
  // The lines of a bill are a table: what, and how much.
  const lines = (list: LineView[], currency: string, caption: string) => (
    <table className="w-full text-sm">
      <caption className="sr-only">{caption}</caption>
      <thead className="sr-only">
        <tr>
          <th scope="col">{t("lines.item")}</th>
          <th scope="col">{t("lines.amount")}</th>
        </tr>
      </thead>
      <tbody>
        {list.map((line, index) => (
          <tr key={index} data-line={line.kind}>
            <td className="py-1.5 pe-3 text-start align-baseline">{lineLabel(line)}</td>
            <td className="py-1.5 text-end align-baseline font-medium">
              {amount(line.amount_minor, currency, line.kind === "adjustment")}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
  // The totals: before VAT, the VAT, and the total, which is the figure the eye goes to (`prominent`).
  const totals = (
    value: Pick<
      PreviewView,
      "net_minor" | "vat_minor" | "gross_minor" | "vat_basis_points" | "carry_forward_minor"
    >,
    currency: string,
    prominent = false,
  ) => (
    <dl className="flex flex-col gap-1.5 border-t pt-3 text-sm">
      <div className="flex items-baseline justify-between gap-3">
        <dt className="text-muted-foreground">{t("totals.net")}</dt>
        <dd data-net={value.net_minor} className="font-medium">
          {amount(value.net_minor, currency)}
        </dd>
      </div>
      <div className="flex items-baseline justify-between gap-3">
        <dt className="text-muted-foreground">
          {t("totals.vat", {
            rate: format.number(value.vat_basis_points / 10_000, {
              style: "percent",
              maximumFractionDigits: 2,
            }),
          })}
        </dt>
        <dd>{amount(value.vat_minor, currency)}</dd>
      </div>
      <div
        className={cn(
          "flex items-baseline justify-between gap-3 font-semibold",
          prominent && "mt-1.5 rounded-lg bg-accent px-4 py-3 text-accent-foreground",
        )}
      >
        <dt>{t("totals.gross")}</dt>
        <dd data-gross={value.gross_minor} className={cn(prominent && "text-h2 text-primary")}>
          {amount(value.gross_minor, currency)}
        </dd>
      </div>
      {value.carry_forward_minor > 0 && (
        <div className="flex items-baseline justify-between gap-3" data-carry>
          <dt className="text-muted-foreground">{t("totals.carry")}</dt>
          <dd>{amount(value.carry_forward_minor, currency)}</dd>
        </div>
      )}
    </dl>
  );
  return { t, labels, format, date, amount, range, limits, lines, totals };
}

// A control for something the product cannot do yet (T459, the owner's word: "dummy for now"): shown where the
// design puts it, disabled, with "coming soon" beside it, so nobody takes it for a broken button.
export function SoonAction({
  icon,
  label,
  tone = "card",
}: {
  icon?: React.ReactNode;
  label: string;
  tone?: "card" | "banner";
}) {
  const t = useTranslations("Billing");
  return (
    <span className="inline-flex flex-wrap items-center gap-2" data-soon>
      <Button
        type="button"
        size="sm"
        variant="secondary"
        disabled
        // "Coming soon" is part of its name, so a screen reader hears why it does nothing.
        aria-label={`${label} (${t("soon")})`}
        className={cn(
          tone === "banner" && "border-primary-foreground/40 bg-primary-foreground text-primary",
        )}
      >
        {icon}
        {label}
      </Button>
      <span
        aria-hidden="true"
        className={cn(
          "text-caption",
          tone === "banner" ? "text-primary-foreground/85" : "text-muted-foreground",
        )}
      >
        {t("soon")}
      </span>
    </span>
  );
}

// The expected charge of the current period (T455; its own card in T459): a preview, computed now, never stored,
// nothing charged. It says it is an estimate, at the top, in words and in a badge. The usage it counted is the
// usage card beside it.
export function ChargeCard({ money, timeZone }: { money: Money; timeZone: string }) {
  const { t, date, range, limits, lines, totals } = useMoneyFormat();
  const body = () => {
    const state = money.preview;
    if (state.status === "unavailable") {
      return (
        <Alert tone="warning" title={t("preview.unavailableTitle")} data-preview-unavailable>
          <p>{t("preview.unavailable")}</p>
        </Alert>
      );
    }
    if (state.status === "error") {
      return (
        <Alert tone="danger" title={t("preview.errorTitle")} data-preview-error>
          <p>{t("preview.error")}</p>
        </Alert>
      );
    }
    const preview = state.preview;
    if (preview === null) {
      return <p className="text-sm text-muted-foreground">{t("preview.none")}</p>;
    }
    const asOf = new Date(preview.as_of);
    // The trial is still running while today, in the business's own zone, is before the day after its last day.
    const trialRunning =
      preview.trial_end_day !== null && localDay(asOf, timeZone) < preview.trial_end_day;
    const empty = preview.lines.length === 0 && preview.carry_forward_minor === 0;
    return (
      <>
        <p className="text-small text-muted-foreground">
          {range(preview.period.first_day, preview.period.end_day)}
          <span aria-hidden="true"> · </span>
          <span className="whitespace-nowrap">
            {t("preview.asOf", { date: date(asOf, timeZone) })}
          </span>
        </p>
        {preview.trial_end_day !== null && (
          <p className="text-small" data-trial-note={trialRunning ? "running" : "over"}>
            {t(trialRunning ? "preview.trialNote" : "preview.trialOver", {
              date: date(lastDayBefore(preview.trial_end_day as string), "UTC"),
            })}
          </p>
        )}
        {empty ? (
          <p className="text-sm text-muted-foreground" data-preview-empty>
            {t("preview.empty")}
          </p>
        ) : (
          <div className="flex flex-col">
            {preview.lines.length > 0 && lines(preview.lines, preview.currency, t("preview.title"))}
            {totals(preview, preview.currency, true)}
          </div>
        )}
        {limits(preview.limits_exceeded)}
      </>
    );
  };
  return (
    <BillingCard
      data-preview={
        money.preview.status === "ok" && money.preview.preview !== null ? "shown" : "none"
      }
    >
      <CardHead
        icon={<CalendarIcon />}
        title={t("preview.title")}
        aside={<Badge tone="brand">{t("preview.estimate")}</Badge>}
        lead={<span data-not-a-bill>{t("preview.notABill")}</span>}
      />
      {body()}
    </BillingCard>
  );
}

// The card on file (T457): its last four and expiry, never a token or the provider's name. Where a card can be added
// (T460) the button leads to the consent step; with no payment provider it is there, disabled, and the note says how
// to do it today.
export function PaymentMethodCard({ money, businessId }: { money: Money; businessId: string }) {
  const { t } = useMoneyFormat();
  const state = money.card;
  const saved = state.status === "ok" && state.card !== null;
  const action = cardAction(money);
  const body = () => {
    if (state.status === "error") {
      return (
        <Alert tone="danger" title={t("card.errorTitle")} data-card-error>
          <p>{t("card.error")}</p>
        </Alert>
      );
    }
    if (state.card === null) {
      return (
        <p className="text-sm text-muted-foreground" data-card-none>
          {t("card.none")}
        </p>
      );
    }
    return (
      <div
        className="flex items-center gap-4 rounded-lg border border-accent-border/70 bg-accent-faint p-4"
        data-card-last-four={state.card.last_four}
      >
        <span
          aria-hidden="true"
          className="flex h-10 w-14 shrink-0 items-center justify-center rounded-md bg-card text-brand shadow-xs [&_svg]:size-6"
        >
          <CardIcon />
        </span>
        <div className="flex min-w-0 flex-col">
          <p className="sr-only">{t("card.ending", { last: state.card.last_four })}</p>
          <p
            aria-hidden="true"
            dir="ltr"
            className="text-start text-h3 tracking-wider whitespace-nowrap tabular-nums"
          >
            •••• {state.card.last_four}
          </p>
          <p className="text-small text-muted-foreground">
            {t("card.expires", {
              month: String(state.card.expiry_month).padStart(2, "0"),
              year: state.card.expiry_year,
            })}
          </p>
        </div>
      </div>
    );
  };
  return (
    <BillingCard data-card>
      <CardHead
        icon={<CardIcon />}
        title={t("card.title")}
        aside={
          saved && (
            <Badge tone="success" check>
              {t("card.saved")}
            </Badge>
          )
        }
      />
      {body()}
      {someStatement(money, (payment) => payment.no_tries_left) && (
        <p className="text-small font-medium" data-card-no-tries>
          {t("card.noTries")}
        </p>
      )}
      <p className="text-small text-muted-foreground">{t("card.lead")}</p>
      <div className="mt-auto flex flex-col gap-2">
        {action !== null ? (
          <CardButton action={action} businessId={businessId} />
        ) : (
          <>
            <SoonAction icon={<PencilIcon />} label={t(saved ? "card.update" : "card.add")} />
            <p className="text-caption text-muted-foreground">{t("card.addNote")}</p>
          </>
        )}
      </div>
    </BillingCard>
  );
}

// The closed statements (T455), newest first: a compact row each (its period, the total, where its payment
// stands, and the invoice download that is not built yet), with the lines and totals one click away. A statement
// is written once and never changes; it is not an invoice, and the card says so.
export function StatementsCard({ money, timeZone }: { money: Money; timeZone: string }) {
  const { t, labels, date, amount, range, limits, lines, totals } = useMoneyFormat();
  const labelSoon = labels("soon");
  const reason = (code: string | null) =>
    isReason(code) ? t(`payment.reasons.${code}`) : t("payment.reasons.unknown");
  // Where one statement's payment stands, in one sentence that adds what the badge does not (the cause, the date,
  // what happens next). What the owner has to DO is the alert at the top of the page.
  const paymentText = (payment: PaymentView) => {
    const noCard = money.card.status === "ok" && money.card.card === null;
    if (payment.no_tries_left) return t("payment.noTries", { reason: reason(payment.reason) });
    if (payment.new_card) return t("payment.newCard");
    switch (payment.state) {
      case "paid":
        return (
          <>
            {payment.paid_at === null
              ? t("payment.paidNoDate")
              : t("payment.paidOn", { date: date(new Date(payment.paid_at), timeZone) })}
            {payment.document_number !== null && payment.document_number !== "" && (
              <>
                {" "}
                {t("payment.document")} <bdi dir="ltr">{payment.document_number}</bdi>
              </>
            )}
          </>
        );
      case "retrying":
        return payment.next_try_at === null
          ? t("payment.retrying", { reason: reason(payment.reason) })
          : t("payment.retryingAt", {
              reason: reason(payment.reason),
              date: date(new Date(payment.next_try_at), timeZone),
            });
      case "exhausted":
        return t("payment.exhausted", { reason: reason(payment.reason) });
      case "waiting":
        return t(noCard ? "payment.waitingNoCard" : "payment.waiting");
      case "nothing_to_charge":
        return t("payment.nothing");
      default:
        return t(`payment.${payment.state}`);
    }
  };
  const body = () => {
    const state = money.statements;
    if (state.status === "error") {
      return (
        <Alert tone="danger" title={t("statements.errorTitle")} data-statements-error>
          <p>{t("statements.error")}</p>
        </Alert>
      );
    }
    if (state.statements.length === 0) {
      return (
        <p className="text-sm text-muted-foreground" data-statements-empty>
          {t("statements.empty")}
        </p>
      );
    }
    return (
      <>
        <ul className="flex flex-col divide-y divide-border">
          {state.statements.map((statement) => {
            const periodRange = range(statement.period.first_day, statement.period.end_day);
            const payment = statement.payment;
            return (
              <li
                key={statement.id}
                className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0"
                data-statement={statement.period_number}
              >
                {/* On a narrow card the amount and the download go to a second line. */}
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span data-payment={payment.state} className="shrink-0">
                    <Badge tone={PAYMENT_TONES[payment.state]} check={payment.state === "paid"}>
                      {t(`payment.state.${payment.state}`)}
                    </Badge>
                  </span>
                  <div className="flex min-w-32 flex-1 flex-col">
                    <h3 className="text-sm font-medium">
                      {t("statements.forPeriod", { range: periodRange })}
                    </h3>
                    <p
                      className="text-caption whitespace-nowrap text-muted-foreground"
                      data-closed-on
                    >
                      {t("statements.closedOn", {
                        date: date(new Date(statement.created_at), timeZone),
                      })}
                    </p>
                  </div>
                  <span className="ms-auto text-sm font-semibold">
                    {amount(statement.gross_minor, statement.currency)}
                  </span>
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    disabled
                    aria-label={`${t("statements.download")} (${labelSoon})`}
                    className="text-brand"
                  >
                    <DownloadIcon />
                  </Button>
                </div>
                <p className="text-small text-muted-foreground">{paymentText(payment)}</p>
                <details className="group">
                  <summary className="w-fit cursor-pointer text-small font-medium text-brand hover:text-brand-hover">
                    {t("statements.details")}
                  </summary>
                  <div className="mt-2 flex flex-col gap-2">
                    {statement.lines.length > 0 &&
                      lines(
                        statement.lines,
                        statement.currency,
                        t("statements.linesCaption", { range: periodRange }),
                      )}
                    {totals(statement, statement.currency)}
                    {limits(statement.limits_exceeded)}
                  </div>
                </details>
              </li>
            );
          })}
        </ul>
        {state.statements.some((statement) => statement.payment.state === "paid") && (
          <p className="text-caption text-muted-foreground" data-document-note>
            {t("statements.documentNote")}
          </p>
        )}
      </>
    );
  };
  return (
    <BillingCard data-statements>
      <CardHead icon={<DocumentIcon />} title={t("statements.title")} lead={t("statements.lead")} />
      {body()}
    </BillingCard>
  );
}

// The alert at the top of the page (T457 review): the worst payment problem among the closed statements, with its
// cause, the next try and what the owner can do (replace the card, or where that is not possible here, contact us; or
// fill in the invoice details on this page). A statement with no try left says to contact us and promises nothing of
// a new card; one whose new card is not yet tried says it will be (T460). The per-statement lines below are the
// history. Several problems: the worst one is told, the rest are counted. Nothing renders when every statement is
// paid, ready or waiting.
const ALERT_TONES: Record<Attention, "danger" | "warning"> = {
  exhausted: "danger",
  refused: "danger",
  retrying: "warning",
  held: "warning",
};
export function PaymentAlert({
  money,
  timeZone,
  businessId,
}: {
  money: Money;
  timeZone: string;
  businessId: string;
}) {
  const t = useTranslations("Billing.money");
  const labels = useTranslations("Billing");
  const format = useFormatter();
  const found = problems(money);
  const worst = found[0];
  if (worst === undefined) return null;
  const payment = worst.payment;
  const state = payment.state as Attention;
  const reasonText = isReason(payment.reason)
    ? t(`payment.reasons.${payment.reason}`)
    : t("payment.reasons.unknown");
  const range = labels("subscription.periodRange", {
    from: format.dateTime(day(worst.period.first_day), { dateStyle: "medium", timeZone: "UTC" }),
    to: format.dateTime(lastDayBefore(worst.period.end_day), {
      dateStyle: "medium",
      timeZone: "UTC",
    }),
  });
  const what = (() => {
    if (payment.new_card) return t("payment.alert.newCard", { range });
    if (state === "retrying") {
      return payment.next_try_at === null
        ? t("payment.alert.retrying", { range, reason: reasonText })
        : t("payment.alert.retryingAt", {
            range,
            reason: reasonText,
            date: format.dateTime(new Date(payment.next_try_at), {
              dateStyle: "medium",
              timeZone,
            }),
          });
    }
    if (state === "exhausted") return t("payment.alert.exhausted", { range, reason: reasonText });
    return t(`payment.alert.${state}`, { range });
  })();
  // A card problem: the owner replaces the card where that is possible here, else it is ours to fix. Missing invoice
  // details are theirs to fill in.
  const cardProblem =
    state !== "refused" &&
    state !== "held" &&
    payment.reason !== "billing_details_missing" &&
    !payment.no_tries_left &&
    !payment.new_card;
  const action = cardProblem ? cardAction(money) : null;
  const next = (() => {
    if (payment.no_tries_left) return t("payment.alert.nextNoTries");
    if (payment.new_card || state === "refused" || state === "held") return null;
    if (payment.reason === "billing_details_missing") {
      return t.rich(
        state === "exhausted" ? "payment.alert.nextDetailsExhausted" : "payment.alert.nextDetails",
        {
          link: (chunks) => (
            <a href="#billing-account" className="underline underline-offset-2">
              {chunks}
            </a>
          ),
        },
      );
    }
    return t(action === null ? "payment.alert.nextCard" : "payment.alert.nextCardHere");
  })();
  return (
    <Alert
      tone={payment.new_card ? "info" : ALERT_TONES[state]}
      title={t(`payment.alert.title.${payment.new_card ? "newCard" : state}`)}
      data-payment-alert={state}
      actions={action !== null && <CardButton action={action} businessId={businessId} />}
    >
      <p>{what}</p>
      {next !== null && <p data-payment-next>{next}</p>}
      {found.length > 1 && (
        <p className="text-muted-foreground" data-payment-more>
          {t("payment.alert.more", { count: found.length - 1 })}
        </p>
      )}
    </Alert>
  );
}
