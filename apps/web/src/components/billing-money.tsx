import { useFormatter, useTranslations } from "next-intl";
import { Alert, Badge, Card, type BadgeTone } from "@aibos/ui";
import type { CardView, LineView, PaymentView, PreviewView, StatementView } from "../api/billing";
import { CARRY_FORWARD_REASON, METRIC_LABELS, day, lastDayBefore } from "./billing-labels";
import { BillingUsage } from "./billing-usage";

// The money of "חיוב" (T455), for the owner and an administrator: what the current period would cost now (a
// preview: computed, never stored, nothing charged) and the closed statements (written once, never changed).
// Neither is an invoice, and the screen says so. The prices are invented until the real ones are set.
//
// Each card has its own state, so that one read failing never takes the page (or the details form) down:
//   preview     ok with null: no subscription yet; ok with a value; `unavailable`: the API's `billing_not_rateable`
//               (a price the catalog lost: the card says what to do); `error`: the read failed.
//   statements  ok (maybe empty) or `error`.
//   card        ok with null (none saved yet), ok with the card (its last four and expiry, never a token) or `error`.
//               Each statement also says where its payment stands (T457), read from its charges.
export type Money = {
  preview:
    { status: "ok"; preview: PreviewView | null } | { status: "unavailable" } | { status: "error" };
  statements: { status: "ok"; statements: StatementView[] } | { status: "error" };
  card: { status: "ok"; card: CardView | null } | { status: "error" };
};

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

export function BillingMoney({ money, timeZone }: { money: Money; timeZone: string }) {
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
      <p className="text-xs text-muted-foreground" data-limits>
        {t("preview.limits", { metrics: metricList(codes) })}
      </p>
    );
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
            <td className="py-0.5 pe-3 text-start align-baseline">
              <span>{lineLabel(line)}</span>
              {/* The price's own id tells a plan from an add-on, as it does on the subscription card. */}
              {(line.kind === "base" || line.kind === "proration") && line.price_id !== null && (
                <span dir="ltr" className="block text-start text-xs text-muted-foreground">
                  {line.price_id}
                </span>
              )}
            </td>
            <td className="py-0.5 text-end align-baseline">
              {amount(line.amount_minor, currency, line.kind === "adjustment")}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
  const totals = (
    value: Pick<
      PreviewView,
      "net_minor" | "vat_minor" | "gross_minor" | "vat_basis_points" | "carry_forward_minor"
    >,
    currency: string,
  ) => (
    <dl className="flex flex-col gap-1 border-t pt-2 text-sm">
      <div className="flex items-baseline justify-between gap-3">
        <dt className="text-muted-foreground">{t("totals.net")}</dt>
        <dd data-net={value.net_minor}>{amount(value.net_minor, currency)}</dd>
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
      <div className="flex items-baseline justify-between gap-3 font-semibold">
        <dt>{t("totals.gross")}</dt>
        <dd data-gross={value.gross_minor}>{amount(value.gross_minor, currency)}</dd>
      </div>
      {value.carry_forward_minor > 0 && (
        <div className="flex items-baseline justify-between gap-3" data-carry>
          <dt className="text-muted-foreground">{t("totals.carry")}</dt>
          <dd>{amount(value.carry_forward_minor, currency)}</dd>
        </div>
      )}
    </dl>
  );
  const previewBody = () => {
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
        <div className="flex flex-col gap-0.5 text-sm text-muted-foreground">
          <p>{range(preview.period.first_day, preview.period.end_day)}</p>
          <p className="whitespace-nowrap">{t("preview.asOf", { date: date(asOf, timeZone) })}</p>
        </div>
        {preview.trial_end_day !== null && (
          <p className="text-sm" data-trial-note={trialRunning ? "running" : "over"}>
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
          <>
            {preview.lines.length > 0 && lines(preview.lines, preview.currency, t("preview.title"))}
            {totals(preview, preview.currency)}
          </>
        )}
        {limits(preview.limits_exceeded)}
        <BillingUsage
          nested
          usage={preview.usage}
          trialUsage={preview.trial_usage}
          trialEndDay={preview.trial_end_day}
        />
      </>
    );
  };
  const reason = (code: string | null) =>
    isReason(code) ? t(`payment.reasons.${code}`) : t("payment.reasons.unknown");
  // Where one statement's payment stands, for the history: a short label, and one sentence that adds what the label does not
  // (the cause, the date, what happens next). What the owner has to DO is the alert at the top of the page.
  const paymentLine = (payment: PaymentView) => {
    const noCard = money.card.status === "ok" && money.card.card === null;
    const text = (() => {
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
    })();
    return (
      <div className="flex items-start gap-2 text-sm" data-payment={payment.state}>
        <Badge
          tone={PAYMENT_TONES[payment.state]}
          check={payment.state === "paid"}
          className="shrink-0"
        >
          {t(`payment.state.${payment.state}`)}
        </Badge>
        <p>{text}</p>
      </div>
    );
  };
  const cardBody = () => {
    const state = money.card;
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
      <div className="flex flex-col gap-0.5 text-sm" data-card-last-four={state.card.last_four}>
        <p>
          {t("card.ending", {
            last: state.card.last_four,
          })}
        </p>
        <p className="text-muted-foreground">
          {t("card.expires", {
            month: String(state.card.expiry_month).padStart(2, "0"),
            year: state.card.expiry_year,
          })}
        </p>
      </div>
    );
  };
  const statementsBody = () => {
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
        <p className="text-sm" data-statements-empty>
          {t("statements.empty")}
        </p>
      );
    }
    return (
      <>
        <ul className="flex flex-col gap-4">
          {state.statements.map((statement) => {
            const periodRange = range(statement.period.first_day, statement.period.end_day);
            const forPeriod = t("statements.forPeriod", { range: periodRange });
            return (
              <li
                key={statement.id}
                className="flex flex-col gap-2 border-t pt-3 first:border-t-0 first:pt-0"
                data-statement={statement.period_number}
              >
                <div className="flex flex-col gap-0.5">
                  <h3 className="text-base font-semibold">{forPeriod}</h3>
                  <p className="whitespace-nowrap text-xs text-muted-foreground" data-closed-on>
                    {t("statements.closedOn", {
                      date: date(new Date(statement.created_at), timeZone),
                    })}
                  </p>
                </div>
                {statement.lines.length > 0 &&
                  lines(
                    statement.lines,
                    statement.currency,
                    t("statements.linesCaption", { range: periodRange }),
                  )}
                {totals(statement, statement.currency)}
                {limits(statement.limits_exceeded)}
                {paymentLine(statement.payment)}
              </li>
            );
          })}
        </ul>
        {state.statements.some((statement) => statement.payment.state === "paid") && (
          <p className="text-xs text-muted-foreground" data-document-note>
            {t("statements.documentNote")}
          </p>
        )}
      </>
    );
  };
  return (
    <>
      <Card
        className="flex flex-col gap-3 p-5"
        data-preview={
          money.preview.status === "ok" && money.preview.preview !== null ? "shown" : "none"
        }
      >
        <div className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold">{t("preview.title")}</h2>
          <p className="text-sm text-muted-foreground" data-not-a-bill>
            {t("preview.notABill")}
          </p>
        </div>
        {previewBody()}
      </Card>
      <Card className="flex flex-col gap-3 p-5" data-card>
        <div className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold">{t("card.title")}</h2>
          <p className="text-sm text-muted-foreground">{t("card.lead")}</p>
        </div>
        {cardBody()}
        <p className="text-xs text-muted-foreground">{t("card.addNote")}</p>
      </Card>
      <Card className="flex flex-col gap-3 p-5" data-statements>
        <div className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold">{t("statements.title")}</h2>
          <p className="text-sm text-muted-foreground">{t("statements.lead")}</p>
        </div>
        {statementsBody()}
      </Card>
    </>
  );
}

// What needs the owner's attention, at the top of the page (T457 review): the worst payment problem among the closed statements, with
// its cause, the next try and what the owner can do on this build (the card cannot be added on the screen yet, so: contact us, or
// fill in the invoice details on this page). The per-statement lines below are the history. Several problems: the worst one is
// told, the rest are counted. Nothing renders when every statement is paid, ready or waiting.
const ATTENTION = ["exhausted", "refused", "retrying", "held"] as const;
type Attention = (typeof ATTENTION)[number];
const ALERT_TONES: Record<Attention, "danger" | "warning"> = {
  exhausted: "danger",
  refused: "danger",
  retrying: "warning",
  held: "warning",
};

export function PaymentAlert({ money, timeZone }: { money: Money; timeZone: string }) {
  const t = useTranslations("Billing.money");
  const labels = useTranslations("Billing");
  const format = useFormatter();
  if (money.statements.status !== "ok") return null;
  const problems = money.statements.statements.filter((statement) =>
    (ATTENTION as readonly string[]).includes(statement.payment.state),
  );
  // The worst state first; of the same state, the newest statement (the list comes newest first).
  const worst = ATTENTION.map((state) =>
    problems.find((statement) => statement.payment.state === state),
  ).find((statement) => statement !== undefined);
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
  // What the owner can do: a card problem is ours to fix for now, missing invoice details are theirs to fill in.
  const next = (() => {
    if (state === "refused" || state === "held") return null;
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
    return t("payment.alert.nextCard");
  })();
  return (
    <Alert
      tone={ALERT_TONES[state]}
      title={t(`payment.alert.title.${state}`)}
      data-payment-alert={state}
    >
      <p>{what}</p>
      {next !== null && <p data-payment-next>{next}</p>}
      {problems.length > 1 && (
        <p className="text-muted-foreground" data-payment-more>
          {t("payment.alert.more", { count: problems.length - 1 })}
        </p>
      )}
    </Alert>
  );
}
