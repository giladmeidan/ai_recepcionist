"use client";

import { useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { Badge, ChatIcon, ChevronDownIcon, cn, StrokeIcon } from "@aibos/ui";
import type { InboxDetail, InboxFilter, InboxRow } from "../api/conversations";
import { conversationsPath } from "../conversations/params";
import {
  countsOf,
  isWaiting,
  lastActivity,
  latestHandoff,
  kindWord,
  namesGiven,
  blockReasonWord,
  blockWho,
  nextStep,
  reasonWord,
  servicesNamed,
} from "../conversations/view";
import { Link } from "../i18n/navigation";
import { BlockControl } from "./conversations-controls";
import { Said } from "./playground-parts";
import { COUNT_WORDS, Contact, OUTCOME_TONE, useCost, useWhen } from "./conversations-parts";

// "פרטי שיחה" (T325): the chat's context beside it, read only from the chat the API already returned (and the customer's
// row of the list, for her counts): no call of its own, no word the data does not hold. The status sits open at the top;
// the rest are folds (a native `details`, so a keyboard and a screen reader open them as they open any), each with a one-line
// digest that says what is inside while it is folded. Everything a customer or a person wrote is drawn as TEXT.

const icon = (path: React.ReactNode) => (
  <StrokeIcon className="mt-0.5 shrink-0 text-brand">{path}</StrokeIcon>
);
const PERSON = icon(
  <>
    <circle cx="8" cy="5.5" r="2.75" />
    <path d="M2.75 14c.6-2.9 2.7-4.5 5.25-4.5s4.65 1.6 5.25 4.5" />
  </>,
);
const CALENDAR = icon(
  <>
    <rect x="2.25" y="3.25" width="11.5" height="10.5" rx="1.5" />
    <path d="M2.25 6.75h11.5M5.5 1.75v3M10.5 1.75v3" />
  </>,
);
const SHOP = icon(
  <>
    <path d="M2.5 6.5v7.25h11V6.5" />
    <path d="M1.75 6.5l1.25-4h10l1.25 4zM6.25 13.75v-4h3.5v4" />
  </>,
);
const HISTORY = icon(
  <>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M8 4.75V8l2.25 1.5" />
  </>,
);
const COIN = icon(
  <>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M9.9 5.6C9.5 5 8.8 4.75 8 4.75c-1.1 0-1.9.55-1.9 1.5 0 2.1 3.9 1.1 3.9 3.4 0 .95-.85 1.6-2 1.6-.85 0-1.6-.3-2.05-.95M8 3.75v1M8 11.25v1" />
  </>,
);
const BAN = icon(
  <>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M3.6 12.4l8.8-8.8" />
  </>,
);
const HELD = icon(
  <>
    <path d="M2.25 3.25h11.5v7.5H8l-3 2.5v-2.5H2.25z" />
    <path d="M5.5 6l3 0" />
  </>,
);
const ACTIVITY = <ChatIcon className="mt-0.5 size-4 shrink-0 text-brand" />;

function Fold({
  name,
  title,
  digest,
  mark,
  open = false,
  wrapDigest = false,
  children,
}: {
  name: string;
  title: string;
  digest: React.ReactNode;
  mark: React.ReactNode;
  open?: boolean;
  // The digest says when and by whom: it wraps rather than being cut short.
  wrapDigest?: boolean;
  children: React.ReactNode;
}) {
  // `open` asks for the fold to be open (a chat that waits, a contact who is blocked). Once open it stays as the person
  // leaves it: a block that is lifted must not fold away the line that says so, nor take the focus with it (T321).
  const [shown, setShown] = useState(open);
  if (open && !shown) setShown(true);
  return (
    <details
      className="group border-t"
      data-details-section={name}
      open={shown}
      onToggle={(event) => setShown(event.currentTarget.open)}
    >
      <summary className="flex min-h-11 cursor-pointer list-none items-start gap-3 rounded-lg px-1 py-3 outline-offset-2 hover:bg-secondary [&::-webkit-details-marker]:hidden">
        {mark}
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          <span
            className={cn(
              "text-small text-muted-foreground",
              wrapDigest ? "wrap-anywhere" : "truncate",
            )}
          >
            {digest}
          </span>
        </span>
        <ChevronDownIcon className="mt-0.5 shrink-0 text-muted-foreground transition-transform duration-fast group-open:rotate-180" />
      </summary>
      <div className="flex flex-col gap-3 ps-8 pe-1 pb-4 text-sm">{children}</div>
    </details>
  );
}

function Pair({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
      <dt className="text-small text-muted-foreground">{term}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  );
}

function Muted({ children }: { children: React.ReactNode }) {
  return <p className="text-muted-foreground">{children}</p>;
}

export function ConversationDetails({
  businessId,
  detail,
  rows,
  timeZone,
  manage,
  filter,
  headingId,
}: {
  businessId: string;
  detail: InboxDetail;
  // The list's rows on this page: the customer's own counts when her row is among them.
  rows: readonly InboxRow[];
  timeZone: string;
  manage: boolean;
  filter: InboxFilter;
  // The id of the panel's heading, so the region is named by it; the dialog that shows the panel on a narrow screen has
  // its own title and passes none.
  headingId?: string;
}) {
  const t = useTranslations("Conversations.details");
  const all = useTranslations("Conversations");
  const outcome = useTranslations("Conversations.outcomeCard");
  const banner = useTranslations("Conversations.banner");
  const format = useFormatter();
  const when = useWhen();
  const cost = useCost();

  const handoff = latestHandoff(detail.handoffs);
  const names = namesGiven(detail);
  const services = servicesNamed(detail);
  const counts = countsOf(detail, rows);
  // Her chats count when there is more than this one, then every other count that is not zero.
  const said = [
    ...(counts.chats > 1 ? ([["chats", "chats"]] as const) : []),
    ...COUNT_WORDS.filter(([key]) => counts[key] > 0),
  ];
  const step = nextStep(detail, manage);
  const handoffs = [...detail.handoffs].sort(
    (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
  );
  const blockText = useTranslations("Conversations.block");
  // A period of the block history as one line: when, by whom (you, or another user: no names exist) and why, if said.
  const periodWords = (period: InboxDetail["block_history"][number]) =>
    [
      blockText("historyBlocked", {
        date: when(period.blocked_at, timeZone),
        who: blockText(blockWho(period.blocked_by_you)),
      }),
      ...(blockReasonWord(period.reason) === null
        ? []
        : [blockText(`reasons.${blockReasonWord(period.reason)!}`)]),
    ].join(" · ");
  const bookings = [...detail.bookings].sort(
    (a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at),
  );

  return (
    <div className="flex flex-col gap-4" data-conversation-details>
      {headingId !== undefined && (
        <h2 id={headingId} className="text-h3">
          {t("title")}
        </h2>
      )}

      {/* The status: open, at the top. A chat that waits for the team says so in the warning tone, with why. */}
      <section
        aria-label={t("status")}
        className="flex flex-col gap-3"
        data-details-section="status"
      >
        {detail.blocked ? (
          <div
            data-details-blocked
            className="flex flex-col gap-1.5 rounded-lg border border-destructive/30 bg-destructive-soft px-3.5 py-3"
          >
            <Badge tone="danger" className="self-start">
              {blockText("badge")}
            </Badge>
            <p className="text-small text-foreground">{blockText("active")}</p>
          </div>
        ) : isWaiting(detail) ? (
          <div
            data-details-intervention
            className="flex flex-col gap-1.5 rounded-lg border border-warning/30 bg-warning-soft px-3.5 py-3"
          >
            <p className="text-sm font-semibold text-warning">{t("interventionTitle")}</p>
            <p className="text-small text-foreground">
              {/* A take-over is the team's own pause, not a handoff of hers: T309's words for a paused chat. */}
              {handoff !== null && reasonWord(handoff.reason) === "owner_took_over"
                ? banner("pausedText")
                : t("interventionText")}
            </p>
          </div>
        ) : detail.paused ? (
          // Answered, and still paused until she is given back (T360).
          <div
            data-details-answered
            className="flex flex-col gap-1.5 rounded-lg border bg-card px-3.5 py-3"
          >
            <Badge tone={OUTCOME_TONE[detail.outcome]} className="self-start">
              {all(`outcome.${detail.outcome}`)}
            </Badge>
            <p className="text-small text-foreground">{banner("pausedTitle")}</p>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={OUTCOME_TONE[detail.outcome]}>{all(`outcome.${detail.outcome}`)}</Badge>
            <span className="text-small text-muted-foreground">
              {detail.live && !detail.resumed ? t("receptionistActive") : t("receptionistIdle")}
            </span>
          </div>
        )}
        {/* A blocked contact is answered by no one: no pause, no reason, no next step to name until the block is lifted (T321). */}
        {!detail.blocked && (
          <div className="flex flex-col gap-3 rounded-lg bg-secondary px-3.5 py-3 text-sm">
            {detail.paused && handoff !== null && (
              <div className="flex flex-col gap-0.5">
                <h3 className="text-small font-semibold">{t("reason")}</h3>
                <p>{outcome(`reason.${reasonWord(handoff.reason)}`)}</p>
                <Said text={handoff.summary} className="text-muted-foreground" />
              </div>
            )}
            <div className="flex flex-col gap-0.5">
              <h3 className="text-small font-semibold">{t("nextTitle")}</h3>
              <p data-next-step={step}>{t(`next.${step}`)}</p>
            </div>
          </div>
        )}
      </section>

      <div className="flex flex-col">
        <Fold
          name="customer"
          title={t("customer")}
          mark={PERSON}
          open={detail.blocked}
          digest={
            <>
              <Contact last4={detail.phone_last4} />
              {names.length > 0 && <> · {names.join(", ")}</>}
            </>
          }
        >
          <dl className="flex flex-col gap-2">
            <Pair term={t("phone")}>
              <Contact last4={detail.phone_last4} />
            </Pair>
            <Pair term={t("names")}>
              {names.length === 0 ? (
                <span className="font-normal text-muted-foreground">{t("noNames")}</span>
              ) : (
                <span dir="auto">{names.join(", ")}</span>
              )}
            </Pair>
          </dl>
          {manage && (
            <BlockControl
              businessId={businessId}
              conversationId={detail.conversation_id}
              blocked={detail.blocked}
            />
          )}
          {detail.other_chats.length > 1 && (
            <div className="flex flex-col gap-1">
              <h4 className="text-small font-medium text-muted-foreground">
                {outcome("otherChats")}
              </h4>
              <ul className="flex list-none flex-col gap-0.5 p-0">
                {detail.other_chats.map((chat) => (
                  <li key={chat.conversation_id}>
                    {chat.current ? (
                      <span className="flex min-h-11 flex-wrap items-center gap-2 px-2 font-medium">
                        <bdi>{when(chat.started_at, timeZone)}</bdi>
                        <Badge tone={OUTCOME_TONE[chat.outcome]}>
                          {all(`outcome.${chat.outcome}`)}
                        </Badge>
                        <span className="text-small text-muted-foreground">
                          {outcome("current")}
                        </span>
                      </span>
                    ) : (
                      <Link
                        href={conversationsPath(businessId, { filter, chat: chat.conversation_id })}
                        scroll={false}
                        className="flex min-h-11 flex-wrap items-center gap-2 rounded-lg px-2 hover:bg-secondary"
                      >
                        <bdi>{when(chat.started_at, timeZone)}</bdi>
                        <Badge tone={OUTCOME_TONE[chat.outcome]}>
                          {all(`outcome.${chat.outcome}`)}
                        </Badge>
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Fold>

        <Fold
          name="activity"
          title={t("activity")}
          mark={ACTIVITY}
          digest={
            said.length === 0
              ? t("noActivity")
              : said.map(([key, word]) => all(`counts.${word}`, { count: counts[key] })).join(" · ")
          }
        >
          <dl className="flex flex-col gap-2">
            <Pair term={t("lastActivity")}>
              <bdi>{when(lastActivity(detail), timeZone)}</bdi>
            </Pair>
          </dl>
          {said.length > 0 && (
            <ul aria-label={all("counts.label")} className="flex list-none flex-wrap gap-1.5 p-0">
              {said.map(([key, word]) => (
                <li key={key} className="rounded-md bg-secondary px-2 py-0.5 text-small">
                  {all(`counts.${word}`, { count: counts[key] })}
                </li>
              ))}
            </ul>
          )}
          {detail.messages_taken.length > 0 && (
            <div className="flex flex-col gap-1.5">
              <h4 className="text-small font-medium text-muted-foreground">
                {outcome("messagesTaken")}
              </h4>
              <ul className="flex list-none flex-col gap-2 p-0">
                {detail.messages_taken.map((taken) => (
                  <li key={taken.id}>
                    <span dir="auto" className="font-medium">
                      {taken.customer_name}
                    </span>{" "}
                    <bdi dir="ltr" className="text-muted-foreground">
                      {taken.phone}
                    </bdi>
                    <Said text={taken.message} />
                  </li>
                ))}
              </ul>
            </div>
          )}
          {detail.leads.length > 0 && (
            <div className="flex flex-col gap-1.5">
              <h4 className="text-small font-medium text-muted-foreground">{outcome("leads")}</h4>
              <ul className="flex list-none flex-col gap-2 p-0">
                {detail.leads.map((lead) => (
                  <li key={lead.id}>
                    <span dir="auto" className="font-medium">
                      {lead.customer_name}
                    </span>{" "}
                    <bdi dir="ltr" className="text-muted-foreground">
                      {lead.phone}
                    </bdi>
                    {lead.service_name !== null && <Said text={lead.service_name} />}
                    <Said text={lead.note} className="text-muted-foreground" />
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Fold>

        <Fold
          name="bookings"
          title={t("bookings")}
          mark={CALENDAR}
          digest={
            bookings.length === 0
              ? t("noBookings")
              : all("counts.bookings", { count: bookings.length })
          }
        >
          {bookings.length === 0 ? (
            <Muted>{t("noBookings")}</Muted>
          ) : (
            <ul aria-label={outcome("bookings")} className="flex list-none flex-col gap-1.5 p-0">
              {bookings.map((booking) => (
                <li key={booking.id} className="flex flex-col">
                  <span dir="auto" className="font-medium">
                    {booking.service_name}
                  </span>
                  <bdi className="text-small text-muted-foreground">
                    {when(booking.starts_at, timeZone)}
                  </bdi>
                </li>
              ))}
            </ul>
          )}
        </Fold>

        <Fold
          name="context"
          title={t("context")}
          mark={SHOP}
          digest={
            services.length > 0
              ? services.join(", ")
              : detail.version === null
                ? t("noServices")
                : outcome("versionValue", { version: detail.version })
          }
        >
          <dl className="flex flex-col gap-2">
            <Pair term={t("services")}>
              {services.length === 0 ? (
                <span className="font-normal text-muted-foreground">{t("noServices")}</span>
              ) : (
                <span dir="auto">{services.join(", ")}</span>
              )}
            </Pair>
            <Pair term={outcome("version")}>
              {detail.version === null ? "–" : outcome("versionValue", { version: detail.version })}
            </Pair>
          </dl>
        </Fold>

        <Fold
          name="handoffs"
          title={t("handoffs")}
          mark={HISTORY}
          open={detail.paused && !detail.blocked}
          digest={
            handoffs.length === 0
              ? outcome("noHandoff")
              : `${outcome(`reason.${reasonWord(handoffs[0]!.reason)}`)} · ${when(handoffs[0]!.created_at, timeZone)}`
          }
        >
          {handoffs.length === 0 ? (
            <Muted>{outcome("noHandoff")}</Muted>
          ) : (
            <ol className="flex list-none flex-col gap-3 p-0">
              {handoffs.map((one) => (
                <li key={one.id} className="flex flex-col gap-0.5">
                  <span className="flex flex-wrap items-baseline justify-between gap-x-2">
                    <span className="font-medium">
                      {outcome(`reason.${reasonWord(one.reason)}`)}
                    </span>
                    <bdi className="text-small text-muted-foreground">
                      {when(one.created_at, timeZone)}
                    </bdi>
                  </span>
                  <Said text={one.summary} className="text-muted-foreground" />
                </li>
              ))}
            </ol>
          )}
        </Fold>

        {detail.block_history.length > 0 && (
          <Fold
            name="blocks"
            title={blockText("historyTitle")}
            mark={BAN}
            wrapDigest
            digest={
              detail.block !== null
                ? blockText("active")
                : blockText("historyUnblocked", {
                    date: when(detail.block_history[0]!.unblocked_at!, timeZone),
                    who: blockText(blockWho(detail.block_history[0]!.unblocked_by_you)),
                  })
            }
          >
            <ol className="flex list-none flex-col gap-3 p-0">
              {detail.block_history.map((period) => (
                <li key={period.id} className="flex flex-col gap-0.5" data-block-period>
                  <span>{periodWords(period)}</span>
                  <span className="text-small text-muted-foreground">
                    {period.unblocked_at === null
                      ? blockText("active")
                      : blockText("historyUnblocked", {
                          date: when(period.unblocked_at, timeZone),
                          who: blockText(blockWho(period.unblocked_by_you)),
                        })}
                  </span>
                </li>
              ))}
            </ol>
          </Fold>
        )}

        {detail.held_messages.length > 0 && (
          <Fold
            name="held"
            title={blockText("heldTitle")}
            mark={HELD}
            digest={
              // The newest of them, as she wrote it (or its kind in words): the time is in each line below.
              <span dir="auto">
                {detail.held_messages.at(-1)!.text ??
                  all(`kind.${kindWord(detail.held_messages.at(-1)!.kind)}`)}
              </span>
            }
          >
            <ul className="flex list-none flex-col gap-2 p-0">
              {detail.held_messages.map((message) => (
                <li key={message.id} className="flex flex-col gap-0.5">
                  <bdi className="text-small text-muted-foreground">
                    {when(message.at, timeZone)}
                  </bdi>
                  {message.text !== null ? (
                    <Said text={message.text} />
                  ) : (
                    <p className="text-muted-foreground">{all(`kind.${kindWord(message.kind)}`)}</p>
                  )}
                </li>
              ))}
            </ul>
          </Fold>
        )}

        <Fold name="cost" title={t("cost")} mark={COIN} digest={<bdi>{cost(detail.cost_usd)}</bdi>}>
          <dl className="flex flex-col gap-2">
            <Pair term={outcome("cost")}>
              <bdi>{cost(detail.cost_usd)}</bdi>
            </Pair>
            <Pair term={t("started")}>
              <bdi>
                {format.dateTime(new Date(detail.started_at), {
                  day: "numeric",
                  month: "short",
                  hour: "2-digit",
                  minute: "2-digit",
                  timeZone,
                })}
              </bdi>
            </Pair>
          </dl>
        </Fold>
      </div>
    </div>
  );
}
