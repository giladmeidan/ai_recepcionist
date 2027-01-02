import { useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Badge, Card } from "@aibos/ui";
import type { InboxRow } from "../api/conversations";
import { nothingWaiting, timeAgo } from "../business/overview";
import type { DashboardData } from "../business/overview-load";
import { detailsPath, publishPath } from "../business/sections";
import { conversationsPath } from "../conversations/params";
import { hasNumber, kindWord } from "../conversations/view";
import { getPathname } from "../i18n/navigation";
import { WaitlistLine } from "./diary-waitlist-count";
import { LinkRow } from "./link-row";

// How many waiting customers are named here; the rest are one link to "שיחות".
const SHOWN = 3;

// The API cuts a preview here, in code points (`inbox_reads.py`, `PREVIEW_CHARS`), and says nothing of it: a preview
// this long is marked as cut.
const PREVIEW_CHARS = 120;

function Words({ title, text }: { title: React.ReactNode; text: React.ReactNode }) {
  return (
    <span className="flex min-w-0 flex-col gap-0.5">
      <span className="text-sm font-semibold text-foreground">{title}</span>
      <span className="text-small wrap-anywhere text-muted-foreground">{text}</span>
    </span>
  );
}

// A waiting customer: the last digits of her number and how long ago, and what she last wrote (her words are text,
// never anything else; two lines at most) or what kind of message it was.
function Customer({ row, now, href }: { row: InboxRow; now: Date; href: string }) {
  const inbox = useTranslations("Conversations");
  const t = useTranslations("Dashboard.waiting");
  const last4 = row.phone_last4;
  const ago = timeAgo(new Date(row.last_message_at), now);
  const preview = row.last_message_preview;
  const cut = preview !== null && [...preview].length >= PREVIEW_CHARS;
  return (
    <LinkRow href={href}>
      <span className="flex min-w-0 flex-1 items-center justify-between gap-3">
        <Words
          title={
            <>
              {hasNumber(last4) ? (
                <bdi dir="ltr" className="tabular-nums">{`•••-${last4}`}</bdi>
              ) : (
                inbox("list.noNumber")
              )}
              <span className="text-small font-normal text-muted-foreground">
                {" · "}
                <span className="whitespace-nowrap">
                  {t(`ago.${ago.unit}`, { count: ago.count })}
                </span>
              </span>
            </>
          }
          text={
            preview ? (
              <span className="line-clamp-2">
                <bdi>{`"${preview}${cut ? "…" : ""}"`}</bdi>
              </span>
            ) : (
              inbox(`kind.${kindWord(row.last_message_kind)}`)
            )
          }
        />
        <Badge tone="warning" className="shrink-0">
          {inbox("list.waitingBadge")}
        </Badge>
      </span>
    </LinkRow>
  );
}

function Line({ children }: { children: React.ReactNode }) {
  return <li className="border-t px-5 py-3.5 text-sm text-muted-foreground">{children}</li>;
}

// "מה מחכה לכם" (T366): the customers who wait for a person, and for an owner or an administrator the suggestions that
// wait and the changes not yet published; with a waiting list (T394), how many of it fit a free time, which the browser
// asks after the page is drawn. "Nothing waits" only when every read came and said so.
export function OverviewWaiting({
  businessId,
  decides,
  data: { now, waiting, suggestions, unpublished, waitlist },
}: {
  businessId: string;
  decides: boolean;
  data: Pick<DashboardData, "now" | "waiting" | "suggestions" | "unpublished" | "waitlist">;
}) {
  const t = useTranslations("Dashboard.waiting");
  const locale = useLocale();
  const headingId = useId();
  const href = (path: string) => getPathname({ href: path, locale });
  const nothing = nothingWaiting({ waiting, suggestions, unpublished }, decides);

  return (
    <section aria-labelledby={headingId}>
      <Card className="p-0">
        <h2 id={headingId} className="px-5 pt-5 pb-3 text-h3">
          {t("title")}
        </h2>
        <ul>
          {waiting === null ? (
            <Line>{t("chatsUnknown")}</Line>
          ) : (
            waiting.rows
              .slice(0, SHOWN)
              .map((row) => (
                <Customer
                  key={row.conversation_id}
                  row={row}
                  now={now}
                  href={href(conversationsPath(businessId, { chat: row.conversation_id }))}
                />
              ))
          )}
          {waiting !== null && waiting.total > SHOWN && (
            <LinkRow href={href(conversationsPath(businessId, { filter: "paused" }))}>
              <span className="text-sm font-medium text-brand">
                {t("all", { count: waiting.total })}
              </span>
            </LinkRow>
          )}
          {waitlist && (
            <WaitlistLine businessId={businessId} alone={nothing} draw={now.getTime()} />
          )}
          {decides && suggestions === null && <Line>{t("suggestionsUnknown")}</Line>}
          {decides && suggestions !== null && suggestions > 0 && (
            <LinkRow href={href(detailsPath(businessId))}>
              <Words title={t("suggestions", { count: suggestions })} text={t("suggestionsText")} />
            </LinkRow>
          )}
          {decides && unpublished === null && <Line>{t("unpublishedUnknown")}</Line>}
          {decides && unpublished !== null && unpublished !== false && (
            <LinkRow href={href(publishPath(businessId))}>
              <Words
                title={t("unpublished")}
                text={t("unpublishedText", { version: unpublished.version })}
              />
            </LinkRow>
          )}
          {nothing && !waitlist && <Line>{t("none")}</Line>}
        </ul>
      </Card>
    </section>
  );
}
