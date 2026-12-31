import { useFormatter, useTranslations } from "next-intl";
import { Alert, Badge, PageHeader, cn, type BadgeTone } from "@aibos/ui";
import type { AccountView, BillingView, SubscriptionView } from "../api/billing";
import type { BusinessView } from "../api/businesses";
import { BillingAccountForm } from "./billing-account-form";
import { ClockIcon, IconTile, StoreIcon } from "./billing-icons";
import { day, lastDayBefore } from "./billing-labels";
import {
  cardAction,
  ChargeCard,
  nextStep,
  PaymentAlert,
  PaymentMethodCard,
  settling,
  SoonAction,
  StatementsCard,
  type Money,
  type NextStep,
} from "./billing-money";
import { BillingUsage } from "./billing-usage";
import { CardButton } from "./card-button";
import { CardNotice } from "./card-notice";
import type { CardNoticeKind } from "../business/card-setup";

// "חיוב ומנוי" (T452; laid out again in T459 after the owner's mockup): the subscription (its state, the end of the
// trial, the current period, what it costs) in a banner at the top, then the usage and the expected charge, then
// the card on file, the closed statements and the buyer's details for a tax invoice. Anyone in the business reads
// the subscription and the usage; the owner and an administrator also read the money and edit the details
// (`can_edit_account`), and anyone else does not see them at all. Every figure is the API's: the screen adds no
// limit, price, rate or date of its own. The prices are invented until the real ones are set, and the screen says
// so. What the product cannot do yet (change the plan, download an invoice, and with no payment provider change the
// card) is shown disabled, marked "coming soon". The owner adds or replaces the card from here (T460).
const TONES: Record<SubscriptionView["status"], BadgeTone> = {
  trialing: "brand",
  active: "success",
  past_due: "danger",
  suspended: "danger",
  canceled: "neutral",
};

export function BillingScreen({
  business,
  view,
  account,
  money = null,
  notice = null,
}: {
  business: BusinessView;
  view: BillingView;
  // Read only for a member who may edit it; null for the rest.
  account: AccountView | null;
  // The preview, the closed statements and the card, read only for the owner and an administrator (T455, T457);
  // null for the rest, who see none of them.
  money?: Money | null;
  // What became of the card setup the owner just came back from (T460).
  notice?: CardNoticeKind | null;
}) {
  const t = useTranslations("Billing");
  const subscription = view.subscription;
  const preview = money !== null && money.preview.status === "ok" ? money.preview.preview : null;
  return (
    <main className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("lead")} />
      {view.placeholder_prices && (
        <Alert tone="info" title={t("placeholder.title")} data-placeholder-prices>
          <p>{t("placeholder.text")}</p>
        </Alert>
      )}
      {/* Always here with the money, so that how often it has drawn the page again is kept. */}
      {money !== null && <CardNotice kind={notice} settling={settling(money)} />}
      {money !== null && (
        <PaymentAlert money={money} timeZone={business.time_zone} businessId={business.id} />
      )}
      <SubscriptionBanner
        subscription={subscription}
        estimate={preview}
        timeZone={business.time_zone}
        manages={view.can_edit_account}
        step={nextStep(money)}
        businessId={business.id}
      />
      {subscription !== null && subscription.status === "trialing" && (
        <TrialCard subscription={subscription} money={money} businessId={business.id} />
      )}
      {(subscription !== null || money !== null) && (
        <div className="grid items-start gap-5 lg:grid-cols-12">
          {subscription !== null && (
            <div className={cn(money !== null ? "lg:col-span-7" : "lg:col-span-12")}>
              {/* The usage the preview counted when there is one (the allowance the bill uses), else the
                  subscription's own: one list either way. */}
              {preview !== null ? (
                <BillingUsage
                  usage={preview.usage}
                  trialUsage={preview.trial_usage}
                  trialEndDay={preview.trial_end_day}
                />
              ) : (
                <BillingUsage
                  usage={subscription.usage}
                  trialUsage={subscription.trial_usage}
                  trialEndDay={subscription.trial_end_day}
                />
              )}
            </div>
          )}
          {money !== null && (
            <div className={cn(subscription !== null ? "lg:col-span-5" : "lg:col-span-12")}>
              <ChargeCard money={money} timeZone={business.time_zone} />
            </div>
          )}
        </div>
      )}
      {/* `grid-cols-1` so a phone's one column is the screen's width, not the widest row's. */}
      <div className="grid grid-cols-1 items-stretch gap-5 md:grid-cols-2 xl:grid-cols-3">
        {money !== null && <PaymentMethodCard money={money} businessId={business.id} />}
        {money !== null && <StatementsCard money={money} timeZone={business.time_zone} />}
        {view.can_edit_account && account !== null ? (
          <BillingAccountForm businessId={business.id} account={account} />
        ) : (
          <p
            className="text-sm text-muted-foreground md:col-span-2 xl:col-span-3"
            data-account-hidden
          >
            {t("account.ownersOnly")}
          </p>
        )}
      </div>
    </main>
  );
}

// The banner: the plan and its state, its price, the dates that matter (the trial's last day, the period) and,
// for the owner and an administrator, the estimate of this period so far. The estimate is the preview's own total,
// called an estimate.
function SubscriptionBanner({
  subscription,
  estimate,
  timeZone,
  manages,
  step,
  businessId,
}: {
  subscription: SubscriptionView | null;
  estimate: Extract<Money["preview"], { status: "ok" }>["preview"];
  timeZone: string;
  // The owner and an administrator: only they would change the plan, so only they see that control.
  manages: boolean;
  // What to do about a payment that is behind, when that is known (T460).
  step: NextStep | null;
  businessId: string;
}) {
  const t = useTranslations("Billing");
  const format = useFormatter();
  const date = (value: Date, zone: string) =>
    format.dateTime(value, { dateStyle: "medium", timeZone: zone });
  const money = (minor: number, currency: string) => (
    <bdi dir="ltr" className="whitespace-nowrap tabular-nums">
      {format.number(minor / 100, { style: "currency", currency })}
    </bdi>
  );
  const status = subscription?.status;
  const failing = status === "past_due" || status === "suspended" ? status : null;
  const todo = manages && failing !== null ? step : null;
  const card = todo === "add" || todo === "replace" ? todo : null;
  const items = subscription?.items.filter((item) => item.active_to === null) ?? [];
  const priced = items.filter((item) => item.price !== null);
  const currencies = new Set(priced.map((item) => item.price!.currency));
  // The price is the sum of what the subscription holds, when every item has a price in one currency.
  const price =
    priced.length > 0 && priced.length === items.length && currencies.size === 1
      ? {
          minor: priced.reduce((sum, item) => sum + item.price!.amount_minor * item.quantity, 0),
          currency: priced[0]!.price!.currency,
        }
      : null;
  // The four columns go side by side only from 54rem of the banner's own width (a container query: the sidebar
  // takes from the window's). Narrower, the plan has a row to itself and the figures, divided from it by a line,
  // go in a row under it (T361).
  const stat =
    "flex flex-col gap-1 border-t border-primary-foreground/20 pt-5 @min-[54rem]:border-t-0 @min-[54rem]:border-s @min-[54rem]:pt-0 @min-[54rem]:ps-6";
  const label = "text-small text-primary-foreground/80";
  return (
    <section
      aria-labelledby="billing-plan"
      className="@container relative overflow-hidden rounded-2xl from-primary via-brand-hover to-brand p-6 text-primary-foreground shadow-md ltr:bg-linear-to-r rtl:bg-linear-to-l sm:p-7"
      data-subscription={subscription?.status ?? "none"}
    >
      <div className="grid gap-6 sm:grid-cols-2 @xl:grid-cols-3 @min-[54rem]:grid-cols-[minmax(0,1.4fr)_repeat(3,minmax(0,1fr))]">
        <div className="flex items-start gap-4 sm:col-span-2 @xl:col-span-3 @min-[54rem]:col-span-1">
          <span
            aria-hidden="true"
            className="flex size-14 shrink-0 items-center justify-center rounded-xl border border-primary-foreground/25 bg-primary-foreground/15 [&_svg]:size-7"
          >
            <StoreIcon />
          </span>
          <div className="flex min-w-0 flex-col gap-2">
            <p className={label}>{t("banner.label")}</p>
            <div className="flex flex-wrap items-center gap-2">
              <h2 id="billing-plan" className="text-h2">
                {subscription === null
                  ? t("banner.noPlan")
                  : t(`banner.planName.${subscription.cycle}`)}
              </h2>
              {subscription && (
                <Badge tone={TONES[subscription.status]}>
                  {t(`subscription.status.${subscription.status}`)}
                </Badge>
              )}
            </div>
            {subscription === null && <p className="text-sm">{t("subscription.none")}</p>}
            <p
              className="text-sm text-primary-foreground/90"
              data-next-step
              data-step={todo ?? undefined}
            >
              {t(`subscription.next.${status ?? "none"}`)}
              {todo !== null && (
                <>
                  {" "}
                  {t.rich(`subscription.step.${todo}`, {
                    link: (chunks) => (
                      <a href="#billing-account" className="underline underline-offset-2">
                        {chunks}
                      </a>
                    ),
                  })}
                </>
              )}
            </p>
            {subscription !== null && manages && (
              <div className="flex flex-wrap items-center gap-3 pt-1">
                {card !== null && (
                  <CardButton tone="banner" action={card} businessId={businessId} />
                )}
                <SoonAction tone="banner" label={t("banner.changePlan")} />
              </div>
            )}
          </div>
        </div>
        {subscription !== null && (
          <>
            <div className={stat}>
              <p className={label}>{t("banner.price")}</p>
              {/* The amount never breaks; its unit may go to the line below, inside the column. */}
              <p className="flex flex-wrap items-baseline gap-x-1.5 text-h1" data-items>
                {price === null ? "—" : money(price.minor, price.currency)}
                {price !== null && (
                  <span className="text-sm font-normal text-primary-foreground/80">
                    {t(`banner.per.${subscription.cycle}`)}
                  </span>
                )}
              </p>
              {/* What the price is made of, when it is more than the plan alone, or a price the catalog lost. */}
              {(items.length > 1 || priced.length < items.length) && (
                <ul className="flex flex-col text-small text-primary-foreground/85">
                  {items.map((item) => (
                    <li key={item.id} className="flex justify-between gap-3">
                      <span>
                        {item.price
                          ? t(`subscription.kinds.${item.price.kind}`)
                          : t("money.lines.unknownPrice")}
                        {item.quantity > 1 && ` × ${item.quantity}`}
                      </span>
                      {item.price && money(item.price.amount_minor, item.price.currency)}
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-small text-primary-foreground/80">
                {subscription.status === "trialing" && (
                  <>
                    {t("banner.trialFree")}
                    <span aria-hidden="true"> · </span>
                  </>
                )}
                {t("subscription.beforeVat")}
              </p>
            </div>
            <div className={stat}>
              {subscription.status === "trialing" && subscription.trial_ends_at !== null ? (
                <>
                  <p className={label}>{t("subscription.trialIncludes")}</p>
                  {/* The instant is the start of the next local day: the last day the trial includes is the
                      one before it, so the instant minus a millisecond is written in the business's zone. */}
                  <p className="text-h2" data-trial-last-day>
                    {date(new Date(Date.parse(subscription.trial_ends_at) - 1), timeZone)}
                  </p>
                </>
              ) : (
                <>
                  <p className={label}>{t("banner.periodEnds")}</p>
                  <p className="text-h2">
                    {date(lastDayBefore(subscription.period.end_day), "UTC")}
                  </p>
                </>
              )}
              <p className="text-small text-primary-foreground/80">
                <span>{t("subscription.period")}: </span>
                <span data-period>
                  {t("subscription.periodRange", {
                    from: date(day(subscription.period.first_day), "UTC"),
                    // The period is half open: its last day is the one before `end_day`.
                    to: date(lastDayBefore(subscription.period.end_day), "UTC"),
                  })}
                </span>
              </p>
            </div>
            {estimate !== null && (
              <div className={stat}>
                <p className={label}>{t("banner.estimate")}</p>
                <p className="text-h2">{money(estimate.gross_minor, estimate.currency)}</p>
                <p className="text-small text-primary-foreground/80">
                  {t("money.preview.asOf", { date: date(new Date(estimate.as_of), timeZone) })}
                  <span aria-hidden="true"> · </span>
                  {t("banner.estimateNote")}
                </p>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}

// What happens when the trial ends, only while there is one: the last day it includes, the day the plan starts to
// be charged (the trial's end day), its price, and whether the owner has anything to do (a card on file, for those
// who see the money). Every date and amount is the subscription's.
function TrialCard({
  subscription,
  money,
  businessId,
}: {
  subscription: SubscriptionView;
  money: Money | null;
  businessId: string;
}) {
  const t = useTranslations("Billing");
  const format = useFormatter();
  if (subscription.trial_end_day === null) return null;
  const date = (value: Date) => format.dateTime(value, { dateStyle: "medium", timeZone: "UTC" });
  const plan = subscription.items.find(
    (item) => item.active_to === null && item.price?.kind === "plan",
  );
  const card = money?.card;
  const action = cardAction(money);
  return (
    <section
      aria-labelledby="billing-trial"
      className="flex items-start gap-3 rounded-xl border border-accent-border/70 bg-accent-faint px-5 py-4"
      data-trial-info
    >
      <IconTile className="size-9 bg-card">
        <ClockIcon />
      </IconTile>
      <div className="flex min-w-0 flex-col gap-1 text-sm">
        <h2 id="billing-trial" className="text-h3">
          {t("trial.title")}
        </h2>
        <p className="text-muted-foreground">
          {t("trial.ends", { date: date(lastDayBefore(subscription.trial_end_day)) })}{" "}
          {t("trial.then", { date: date(day(subscription.trial_end_day)) })}
          {plan?.price && (
            <>
              {" "}
              {t("trial.price", {
                amount: format.number(plan.price.amount_minor / 100, {
                  style: "currency",
                  currency: plan.price.currency,
                }),
                per: t(`banner.per.${subscription.cycle}`),
              })}
            </>
          )}
        </p>
        {card !== undefined && card.status === "ok" && (
          <>
            <p className="font-medium" data-trial-action={card.card === null ? "card" : "none"}>
              {card.card !== null
                ? t("trial.ready")
                : t(action === null ? "trial.needCard" : "trial.needCardHere")}
            </p>
            {action === "add" && <CardButton action={action} businessId={businessId} />}
          </>
        )}
      </div>
    </section>
  );
}
