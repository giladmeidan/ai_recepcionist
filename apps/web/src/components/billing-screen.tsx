import { useFormatter, useTranslations } from "next-intl";
import { Alert, Badge, Card, PageHeader, type BadgeTone } from "@aibos/ui";
import type { AccountView, BillingView, SubscriptionView } from "../api/billing";
import type { BusinessView } from "../api/businesses";
import { BillingAccountForm } from "./billing-account-form";

// "חיוב" (T452): the subscription (its state, the end of the trial, the current period, what it holds) and the
// buyer's details for a tax invoice. Anyone in the business reads the subscription; the owner and an administrator
// edit the details (`can_edit_account`), and anyone else does not see them at all. The prices are invented until
// the real ones are set, and the screen says so.
const TONES: Record<SubscriptionView["status"], BadgeTone> = {
  trialing: "neutral",
  active: "success",
  past_due: "danger",
  suspended: "danger",
  canceled: "neutral",
};

const DAY = 86_400_000;

// The label of a catalog metric (T453). A code the screen does not know yet is shown as it is, never hidden: a
// metric added to the catalog shows up here before anyone has named it.
const METRIC_LABELS: Record<string, "whatsappPart" | "turn" | "booking"> = {
  "whatsapp.outbound_part": "whatsappPart",
  "receptionist.turn": "turn",
  "booking.confirmed": "booking",
};

// A local date ("2026-12-16") is a calendar day, not an instant: it is written in UTC so no zone moves it.
const day = (value: string) => new Date(`${value}T00:00:00Z`);

export function BillingScreen({
  business,
  view,
  account,
}: {
  business: BusinessView;
  view: BillingView;
  // Read only for a member who may edit it; null for the rest.
  account: AccountView | null;
}) {
  const t = useTranslations("Billing");
  const format = useFormatter();
  const subscription = view.subscription;
  const date = (value: Date, timeZone: string) =>
    format.dateTime(value, { dateStyle: "medium", timeZone });
  return (
    <main className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("lead")} />
      {view.placeholder_prices && (
        <Alert tone="info" title={t("placeholder.title")} data-placeholder-prices>
          <p>{t("placeholder.text")}</p>
        </Alert>
      )}
      <Card className="flex flex-col gap-4 p-5" data-subscription={subscription?.status ?? "none"}>
        <div className="flex items-start justify-between gap-3">
          <h2 className="text-lg font-semibold">{t("subscription.title")}</h2>
          {subscription && (
            <Badge tone={TONES[subscription.status]}>
              {t(`subscription.status.${subscription.status}`)}
            </Badge>
          )}
        </div>
        {subscription === null ? (
          <>
            <p className="text-sm text-muted-foreground">{t("subscription.none")}</p>
            <p className="text-sm" data-next-step>
              {t("subscription.next.none")}
            </p>
          </>
        ) : (
          <>
            <dl className="flex flex-col gap-3 text-sm">
              <div className="grid gap-0.5 sm:grid-cols-[10rem_1fr] sm:gap-x-6">
                <dt className="text-muted-foreground">{t("subscription.cycle")}</dt>
                <dd>{t(`subscription.cycles.${subscription.cycle}`)}</dd>
              </div>
              {subscription.status === "trialing" && subscription.trial_ends_at !== null && (
                <div className="grid gap-0.5 sm:grid-cols-[10rem_1fr] sm:gap-x-6">
                  <dt className="text-muted-foreground">{t("subscription.trialIncludes")}</dt>
                  {/* The instant is the start of the next local day: the last day the trial includes is the
                      one before it, so the instant minus a millisecond is written in the business's zone. */}
                  <dd data-trial-last-day>
                    {date(new Date(Date.parse(subscription.trial_ends_at) - 1), business.time_zone)}
                  </dd>
                </div>
              )}
              <div className="grid gap-0.5 sm:grid-cols-[10rem_1fr] sm:gap-x-6">
                <dt className="text-muted-foreground">{t("subscription.period")}</dt>
                <dd data-period>
                  {t("subscription.periodRange", {
                    from: date(day(subscription.period.first_day), "UTC"),
                    // The period is half open: its last day is the one before `end_day`.
                    to: date(new Date(day(subscription.period.end_day).getTime() - DAY), "UTC"),
                  })}
                </dd>
              </div>
            </dl>
            <div className="flex flex-col gap-2">
              <h3 className="text-base font-semibold">{t("subscription.items")}</h3>
              <ul className="flex flex-col gap-1 text-sm" data-items>
                {subscription.items
                  .filter((item) => item.active_to === null)
                  .map((item) => (
                    <li key={item.id} className="flex items-baseline justify-between gap-3">
                      <span className="flex flex-col">
                        <span>
                          {item.price ? t(`subscription.kinds.${item.price.kind}`) : item.price_id}
                          {item.quantity > 1 && ` × ${item.quantity}`}
                        </span>
                        {item.price && (
                          <span dir="ltr" className="text-xs text-muted-foreground">
                            {item.price_id}
                          </span>
                        )}
                      </span>
                      {item.price && (
                        <span dir="ltr" className="text-muted-foreground">
                          {format.number(item.price.amount_minor / 100, {
                            style: "currency",
                            currency: item.price.currency,
                          })}
                        </span>
                      )}
                    </li>
                  ))}
              </ul>
              {view.placeholder_prices && (
                <p className="text-xs text-muted-foreground">{t("subscription.beforeVat")}</p>
              )}
            </div>
            <p className="text-sm" data-next-step>
              {t(`subscription.next.${subscription.status}`)}
            </p>
          </>
        )}
      </Card>
      {subscription !== null && (
        <Card className="flex flex-col gap-3 p-5" data-usage>
          <div className="flex flex-col gap-1">
            <h2 className="text-lg font-semibold">{t("usage.title")}</h2>
            <p className="text-sm text-muted-foreground">{t("usage.lead")}</p>
          </div>
          <ul className="flex flex-col gap-2 text-sm">
            {subscription.usage.map((line) => {
              const label = METRIC_LABELS[line.metric];
              return (
                <li
                  key={line.metric}
                  className="flex items-baseline justify-between gap-3"
                  data-metric={line.metric}
                >
                  <span>{label ? t(`usage.metrics.${label}`) : line.metric}</span>
                  <span className="flex flex-col items-end">
                    <span data-used={line.used}>
                      {line.included !== null && line.included > 0
                        ? t("usage.usedOf", {
                            used: format.number(line.used),
                            included: format.number(line.included),
                          })
                        : format.number(line.used)}
                    </span>
                    {line.included === 0 && (
                      <span className="text-xs text-muted-foreground">
                        {t("usage.notIncluded")}
                      </span>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
          {subscription.usage.some((line) => line.included === null) && (
            <p className="text-xs text-muted-foreground" data-allowance-unknown>
              {t("usage.unknownAllowance")}
            </p>
          )}
          <p className="text-xs text-muted-foreground">{t("usage.notCounted")}</p>
        </Card>
      )}
      {view.can_edit_account && account !== null ? (
        <BillingAccountForm businessId={business.id} account={account} />
      ) : (
        <p className="text-sm text-muted-foreground" data-account-hidden>
          {t("account.ownersOnly")}
        </p>
      )}
    </main>
  );
}
