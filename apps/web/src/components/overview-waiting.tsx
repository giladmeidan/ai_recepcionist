import { useId } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { Badge, Card } from "@aibos/ui";
import type { InboxRow } from "../api/conversations";
import type { DashboardData } from "../business/overview-load";
import { detailsPath, publishPath } from "../business/sections";
import { conversationsPath } from "../conversations/params";
import { hasNumber, kindWord } from "../conversations/view";
import { getPathname } from "../i18n/navigation";
import { LinkRow } from "./link-row";

// How many waiting customers are named here; the rest are one link to "שיחות".
const SHOWN = 3;

function Words({ title, text }: { title: React.ReactNode; text: React.ReactNode }) {
  return (
    <span className="flex min-w-0 flex-col gap-0.5">
      <span className="text-sm font-semibold text-foreground">{title}</span>
      <span className="text-small wrap-anywhere text-muted-foreground">{text}</span>
    </span>
  );
}

// A waiting customer: the last digits of her number, what she last wrote (her words are text, never anything else) or
// what kind of message it was, and how long ago.
function Customer({ row, now, href }: { row: InboxRow; now: Date; href: string }) {
  const inbox = useTranslations("Conversations");
  const format = useFormatter();
  const last4 = row.phone_last4;
  return (
    <LinkRow href={href}>
      <span className="flex min-w-0 items-center justify-between gap-3">
        <Words
          title={
            hasNumber(last4) ? (
              <bdi dir="ltr" className="tabular-nums">{`•••-${last4}`}</bdi>
            ) : (
              inbox("list.noNumber")
            )
          }
          text={
            <>
              {row.last_message_preview ? (
                <bdi>{`"${row.last_message_preview}"`}</bdi>
              ) : (
                inbox(`kind.${kindWord(row.last_message_kind)}`)
              )}
              {" · "}
              <span className="whitespace-nowrap">
                {format.relativeTime(new Date(row.last_message_at), now)}
              </span>
            </>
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
// wait and the changes not yet published. "Nothing waits" only when every read came and said so.
export function OverviewWaiting({
  businessId,
  decides,
  data: { now, waiting, suggestions, unpublished, published },
}: {
  businessId: string;
  decides: boolean;
  data: Pick<DashboardData, "now" | "waiting" | "suggestions" | "unpublished" | "published">;
}) {
  const t = useTranslations("Dashboard.waiting");
  const locale = useLocale();
  const headingId = useId();
  const href = (path: string) => getPathname({ href: path, locale });
  const nothing =
    waiting?.total === 0 && (!decides || (suggestions === 0 && unpublished === false));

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
          {decides && suggestions === null && <Line>{t("suggestionsUnknown")}</Line>}
          {decides && suggestions !== null && suggestions > 0 && (
            <LinkRow href={href(detailsPath(businessId))}>
              <Words title={t("suggestions", { count: suggestions })} text={t("suggestionsText")} />
            </LinkRow>
          )}
          {decides && unpublished === null && <Line>{t("unpublishedUnknown")}</Line>}
          {decides && unpublished === true && published !== null && published !== false && (
            <LinkRow href={href(publishPath(businessId))}>
              <Words
                title={t("unpublished")}
                text={t("unpublishedText", { version: published.version })}
              />
            </LinkRow>
          )}
          {nothing && <Line>{t("none")}</Line>}
        </ul>
      </Card>
    </section>
  );
}
