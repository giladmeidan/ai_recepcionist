import { useFormatter, useTranslations } from "next-intl";
import { Alert, Badge, Card } from "@aibos/ui";
import type { LineView, PreviewView, StatementView } from "../api/billing";
import { CARRY_FORWARD_REASON, METRIC_LABELS, day, lastDayBefore } from "./billing-labels";

// The money of "חיוב" (T455), for the owner and an administrator: what the current period would cost now (a
// preview: computed, never stored, nothing charged) and the closed statements (written once, never changed).
// Neither is an invoice, and the screen says so. The prices are invented until the real ones are set.
export type Money = {
  // null before a subscription starts, or when the subscription cannot be priced (`rateable: false`).
  preview: PreviewView | null;
  rateable: boolean;
  statements: StatementView[];
};

export function BillingMoney({ money, timeZone }: { money: Money; timeZone: string }) {
  const t = useTranslations("Billing.money");
  const labels = useTranslations("Billing");
  const format = useFormatter();
  const date = (value: Date, zone: string) =>
    format.dateTime(value, { dateStyle: "medium", timeZone: zone });
  const amount = (minor: number, currency: string) => (
    <span dir="ltr" className="tabular-nums">
      {format.number(minor / 100, { style: "currency", currency })}
    </span>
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
  const lineLabel = (line: LineView) => {
    if (line.kind === "adjustment") {
      return line.reason === CARRY_FORWARD_REASON ? t("lines.carryForward") : (line.reason ?? "");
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
  const lines = (list: LineView[], currency: string) => (
    <ul className="flex flex-col gap-1 text-sm">
      {list.map((line, index) => (
        <li key={index} className="flex items-baseline justify-between gap-3" data-line={line.kind}>
          <span>{lineLabel(line)}</span>
          {amount(line.amount_minor, currency)}
        </li>
      ))}
    </ul>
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
  const preview = money.preview;
  return (
    <>
      <Card className="flex flex-col gap-3 p-5" data-preview={preview === null ? "none" : "shown"}>
        <div className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold">{t("preview.title")}</h2>
          <p className="text-sm text-muted-foreground" data-not-a-bill>
            {t("preview.notABill")}
          </p>
        </div>
        {!money.rateable ? (
          <Alert tone="warning" title={t("preview.unavailable")} data-preview-unavailable />
        ) : preview === null ? (
          <p className="text-sm text-muted-foreground">{t("preview.none")}</p>
        ) : (
          <>
            <p className="text-sm text-muted-foreground">
              {range(preview.period.first_day, preview.period.end_day)}
              {" · "}
              {t("preview.asOf", { date: date(new Date(preview.as_of), timeZone) })}
            </p>
            {preview.trial_end_day !== null && (
              <p className="text-sm" data-trial-note>
                {t("preview.trialNote", {
                  date: date(lastDayBefore(preview.trial_end_day), "UTC"),
                })}
              </p>
            )}
            {preview.lines.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("preview.empty")}</p>
            ) : (
              lines(preview.lines, preview.currency)
            )}
            {totals(preview, preview.currency)}
            {preview.limits_exceeded.length > 0 && (
              <p className="text-xs text-muted-foreground" data-limits>
                {t("preview.limits", {
                  metrics: preview.limits_exceeded.map(metric).join(", "),
                })}
              </p>
            )}
            {preview.trial_end_day !== null && (
              <div className="flex flex-col gap-1" data-trial-usage>
                <h3 className="text-sm font-semibold">{t("preview.trialUsage")}</h3>
                <ul className="flex flex-col gap-1 text-sm text-muted-foreground">
                  {preview.trial_usage.map((line) => (
                    <li key={line.metric} className="flex justify-between gap-3">
                      <span>{metric(line.metric)}</span>
                      <span>{format.number(line.used)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {preview.placeholder_prices && (
              <p className="text-xs text-muted-foreground">{labels("subscription.beforeVat")}</p>
            )}
          </>
        )}
      </Card>
      <Card className="flex flex-col gap-3 p-5" data-statements>
        <div className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold">{t("statements.title")}</h2>
          <p className="text-sm text-muted-foreground">{t("statements.lead")}</p>
        </div>
        {money.statements.length === 0 ? (
          <p className="text-sm" data-statements-empty>
            {t("statements.empty")}
          </p>
        ) : (
          <ul className="flex flex-col gap-4">
            {money.statements.map((statement) => (
              <li
                key={statement.id}
                className="flex flex-col gap-2 border-t pt-3 first:border-t-0 first:pt-0"
                data-statement={statement.period_number}
              >
                <div className="flex items-baseline justify-between gap-3">
                  <h3 className="text-base font-semibold">
                    {t("statements.forPeriod", {
                      range: range(statement.period.first_day, statement.period.end_day),
                    })}
                  </h3>
                  <Badge tone="neutral">{amount(statement.gross_minor, statement.currency)}</Badge>
                </div>
                {statement.lines.length > 0 && lines(statement.lines, statement.currency)}
                {totals(statement, statement.currency)}
                {statement.limits_exceeded.length > 0 && (
                  <p className="text-xs text-muted-foreground" data-limits>
                    {t("preview.limits", {
                      metrics: statement.limits_exceeded.map(metric).join(", "),
                    })}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
