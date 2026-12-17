import { useFormatter, useTranslations } from "next-intl";
import { Badge, type BadgeTone, Card, cn, EmptyState, TabLink, TabsList } from "@aibos/ui";
import type {
  InboxDetail,
  InboxFilter,
  InboxPage,
  InboxRow,
  StaffReply,
} from "../api/conversations";
import { failureWords } from "../chat/failure";
import { conversationsPath } from "../conversations/params";
import {
  deliveryTone,
  deliveryWord,
  hasNumber,
  kindWord,
  reasonWord,
  timeline,
  whatSaid,
  type CountKey,
} from "../conversations/view";
import { Link } from "../i18n/navigation";
import { ChatAction, ChatNote, AgentBubble } from "./chat-parts";
import { ActionLine, Bubble, Said } from "./playground-parts";

// The pieces of the screen of "שיחות" (T309, after the design's Calls.dc.html, cut down to what exists: no recording, no
// duration, no export, no ₪). Pure drawing: what the person may do is `conversations-screen.tsx`. Everything a customer or
// a person wrote is drawn as TEXT, with `dir="auto"`.

const OUTCOME_TONE: Record<InboxRow["outcome"], BadgeTone> = {
  paused: "warning",
  handed_off: "warning",
  booked: "success",
  message_taken: "brand",
  lead: "brand",
  unanswered: "neutral",
  failed: "danger",
  answered: "neutral",
};

// The customer: the last four digits of her number (the rest is masked, left to right, as the design masks it), or "no
// number" when she has none.
export function Contact({ last4 }: { last4: string | null }) {
  const t = useTranslations("Conversations.list");
  return hasNumber(last4) ? (
    <bdi dir="ltr" className="tabular-nums">
      {`•••-${last4}`}
    </bdi>
  ) : (
    <span>{t("noNumber")}</span>
  );
}

function useWhen() {
  const format = useFormatter();
  return (iso: string, timeZone: string) =>
    format.dateTime(new Date(iso), {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      timeZone,
    });
}

function useCost() {
  const t = useTranslations("Conversations");
  const format = useFormatter();
  return (usd: number) =>
    t("cost", {
      cost: format.number(usd, { minimumFractionDigits: 2, maximumFractionDigits: 4 }),
    });
}

const COUNT_WORDS = [
  ["bookings", "bookings"],
  ["messages_taken", "messagesTaken"],
  ["leads", "leads"],
  ["handoffs", "handoffs"],
  ["unanswered", "unanswered"],
  ["failed_turns", "failedTurns"],
  ["refused_tools", "refusedTools"],
] as const satisfies readonly (readonly [CountKey, string])[];

// ---- the list ---------------------------------------------------------------------------------------------------

function Row({
  businessId,
  row,
  query,
  chosen,
  timeZone,
}: {
  businessId: string;
  row: InboxRow;
  query: { filter: InboxFilter; cursor: string | null };
  chosen: string | null;
  timeZone: string;
}) {
  const t = useTranslations("Conversations");
  const when = useWhen();
  const cost = useCost();
  const counts = COUNT_WORDS.filter(([key]) => row.counts[key] > 0);
  const current = row.conversation_id === chosen;
  return (
    <li>
      <Link
        href={conversationsPath(businessId, { ...query, chat: row.conversation_id })}
        scroll={false}
        aria-current={current ? "true" : undefined}
        data-paused={row.paused ? "true" : undefined}
        className={cn(
          "flex min-h-11 flex-col gap-1.5 rounded-lg px-3 py-2.5 text-sm text-foreground transition-[background-color] hover:bg-secondary",
          current && "bg-accent",
          row.paused && !current && "bg-warning-soft",
        )}
      >
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-medium">
            <Contact last4={row.phone_last4} />
          </span>
          <span className="ms-auto text-small text-muted-foreground">
            <bdi>{when(row.last_message_at, timeZone)}</bdi>
          </span>
        </span>
        <span dir="auto" className="line-clamp-2 text-muted-foreground wrap-anywhere">
          {row.last_message_preview ?? t(`kind.${kindWord(row.last_message_kind)}`)}
        </span>
        <span className="flex flex-wrap items-center gap-1.5">
          {row.paused && <Badge tone="warning">{t("list.waitingBadge")}</Badge>}
          {!row.paused && (
            <Badge tone={OUTCOME_TONE[row.outcome]}>{t(`outcome.${row.outcome}`)}</Badge>
          )}
          {row.counts.chats > 1 && (
            <span className="text-small text-muted-foreground">
              {t("counts.chats", { count: row.counts.chats })}
            </span>
          )}
          {counts.map(([key, word]) => (
            <span key={key} className="text-small text-muted-foreground">
              {t(`counts.${word}`, { count: row.counts[key] })}
            </span>
          ))}
          <span className="ms-auto text-small text-muted-foreground">
            <bdi>{cost(row.cost_usd)}</bdi>
          </span>
        </span>
      </Link>
    </li>
  );
}

export function ConversationList({
  businessId,
  page,
  query,
  chosen,
  timeZone,
}: {
  businessId: string;
  page: InboxPage;
  query: { filter: InboxFilter; cursor: string | null };
  chosen: string | null;
  timeZone: string;
}) {
  const t = useTranslations("Conversations.list");
  const tabs: [InboxFilter, number][] = [
    ["all", page.totals.contacts],
    ["paused", page.totals.waiting],
    ["unanswered", page.totals.unanswered],
  ];
  return (
    <section aria-labelledby="conversations-list" className="min-w-0">
      <Card className="px-3 py-4.5">
        <div className="mb-2 px-2">
          <h2 id="conversations-list" className="text-h3">
            {t("title")}
          </h2>
        </div>
        <TabsList aria-label={t("filtersLabel")} className="mb-2">
          {tabs.map(([filter, count]) => (
            <TabLink key={filter} asChild current={query.filter === filter}>
              <Link href={conversationsPath(businessId, { filter })}>
                {t(filter)} <bdi className="text-small tabular-nums">{count}</bdi>
              </Link>
            </TabLink>
          ))}
        </TabsList>
        {page.rows.length === 0 ? (
          <EmptyState
            titleAs="p"
            title={query.filter === "all" ? t("emptyTitle") : t("emptyFilteredTitle")}
            description={query.filter === "all" ? t("emptyText") : t("emptyFilteredText")}
            action={
              query.filter === "all" ? undefined : (
                <Link href={conversationsPath(businessId)} className="text-primary underline">
                  {t("all")}
                </Link>
              )
            }
          />
        ) : (
          <ul aria-label={t("label")} className="flex list-none flex-col gap-0.5 p-0">
            {page.rows.map((row) => (
              <Row
                key={row.contact_id}
                businessId={businessId}
                row={row}
                query={query}
                chosen={chosen}
                timeZone={timeZone}
              />
            ))}
          </ul>
        )}
        {(page.next_cursor !== null || query.cursor !== null) && (
          <div className="mt-2 flex flex-wrap gap-4 px-2 text-small">
            {query.cursor !== null && (
              <Link
                href={conversationsPath(businessId, { filter: query.filter })}
                className="min-h-11 content-center text-primary underline"
              >
                {t("first")}
              </Link>
            )}
            {page.next_cursor !== null && (
              <Link
                href={conversationsPath(businessId, {
                  filter: query.filter,
                  cursor: page.next_cursor,
                })}
                className="min-h-11 content-center text-primary underline"
              >
                {t("next")}
              </Link>
            )}
          </div>
        )}
      </Card>
    </section>
  );
}

// ---- the transcript ---------------------------------------------------------------------------------------------

function Delivery({ reply, timeZone }: { reply: StaffReply; timeZone: string }) {
  const t = useTranslations("Conversations.delivery");
  const when = useWhen();
  const word = deliveryWord(reply);
  return (
    <p
      role="status"
      className="flex flex-wrap items-center gap-2 self-start text-small text-muted-foreground"
    >
      <Badge
        tone={deliveryTone(word)}
        data-delivery={word}
        aria-label={`${t("label")}: ${t(word)}`}
      >
        {t(word)}
      </Badge>
      <bdi>{when(reply.delivery_status_at ?? reply.created_at, timeZone)}</bdi>
    </p>
  );
}

function StaffEntry({ reply, timeZone }: { reply: StaffReply; timeZone: string }) {
  const t = useTranslations("Conversations.chat");
  return (
    <li className="flex flex-col gap-2" data-entry="staff">
      <AgentBubble name={t("staff")} className="border border-accent-border bg-accent-faint">
        <Said text={reply.text} />
      </AgentBubble>
      <Delivery reply={reply} timeZone={timeZone} />
    </li>
  );
}

function TurnEntry({ turn }: { turn: InboxDetail["turns"][number] }) {
  const t = useTranslations("Conversations.chat");
  const playground = useTranslations("Playground");
  const said = whatSaid(turn.customer_text);
  const parts = turn.reply?.parts ?? [];
  const texts = parts.flatMap((part) => (part.type === "text" ? [part.text] : []));
  const options = parts.flatMap((part) =>
    part.type === "choices" ? part.options.map((option) => option.label) : [],
  );
  const words = failureWords(turn.failure_code);
  const silent = turn.failure_code === "paused";
  return (
    <li className="flex flex-col gap-2" data-entry="turn" data-silent={silent ? "true" : undefined}>
      <Bubble who="customer">
        {said === "text" ? (
          <Said text={turn.customer_text} />
        ) : (
          <p className="text-muted-foreground italic">
            {said === "non_text" ? t("nonText") : t("lateText")}
          </p>
        )}
      </Bubble>
      {turn.actions.map((action, index) => (
        <ActionLine key={index} action={action} />
      ))}
      {turn.state === "replied" && turn.reply !== null && (
        <>
          <Bubble who="receptionist">
            {texts.map((text, index) => (
              <Said key={index} text={text} className={index > 0 ? "mt-2" : undefined} />
            ))}
          </Bubble>
          {turn.reply.outcome === "unknown" && (
            <Badge tone="warning" className="self-start">
              {playground("outcomeUnknown")}
            </Badge>
          )}
          {options.length > 0 && (
            <ul
              aria-label={t("offered")}
              className="flex list-none flex-wrap gap-2 self-start p-0 text-small"
            >
              {options.map((label, index) => (
                <li
                  key={index}
                  dir="auto"
                  className="rounded-lg border bg-card px-3 py-1.5 wrap-anywhere"
                >
                  {label}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {turn.state === "running" && (
        <Bubble who="receptionist" className="text-muted-foreground">
          {t("running")}
        </Bubble>
      )}
      {turn.state === "failed" &&
        (silent ? (
          <ChatNote>{t("silent")}</ChatNote>
        ) : (
          <ChatAction>
            {words === "refused"
              ? t("notAnswered")
              : words === "budget"
                ? t("budget")
                : t("failed")}
          </ChatAction>
        ))}
    </li>
  );
}

export function Transcript({ detail, timeZone }: { detail: InboxDetail; timeZone: string }) {
  const t = useTranslations("Conversations.detail");
  const entries = timeline(detail);
  return (
    <section aria-label={t("transcript")} className="flex flex-col gap-3">
      {entries.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("noTurns")}</p>
      ) : (
        <ol className="flex list-none flex-col gap-4 p-0">
          {entries.map((entry) =>
            entry.kind === "turn" ? (
              <TurnEntry key={`t${entry.turn.turn}`} turn={entry.turn} />
            ) : (
              <StaffEntry key={entry.reply.id} reply={entry.reply} timeZone={timeZone} />
            ),
          )}
        </ol>
      )}
    </section>
  );
}

// ---- the outcome ------------------------------------------------------------------------------------------------

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <h3 className="text-small font-medium text-muted-foreground">{title}</h3>
      {children}
    </div>
  );
}

export function OutcomeCard({
  businessId,
  detail,
  timeZone,
  filter,
}: {
  businessId: string;
  detail: InboxDetail;
  timeZone: string;
  filter: InboxFilter;
}) {
  const t = useTranslations("Conversations.outcomeCard");
  const all = useTranslations("Conversations");
  const when = useWhen();
  const cost = useCost();
  return (
    <section aria-labelledby="conversations-outcome">
      <Card className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="conversations-outcome" className="text-h3">
            {t("title")}
          </h2>
          <Badge tone={OUTCOME_TONE[detail.outcome]}>{all(`outcome.${detail.outcome}`)}</Badge>
        </div>

        <Block title={t("handoffs")}>
          {detail.handoffs.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("noHandoff")}</p>
          ) : (
            <ul className="flex list-none flex-col gap-2 p-0 text-sm">
              {detail.handoffs.map((handoff) => (
                <li key={handoff.id}>
                  <span className="font-medium">{t(`reason.${reasonWord(handoff.reason)}`)}</span>
                  <Said text={handoff.summary} className="text-muted-foreground" />
                </li>
              ))}
            </ul>
          )}
        </Block>

        {detail.messages_taken.length > 0 && (
          <Block title={t("messagesTaken")}>
            <ul className="flex list-none flex-col gap-2 p-0 text-sm">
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
          </Block>
        )}

        {detail.leads.length > 0 && (
          <Block title={t("leads")}>
            <ul className="flex list-none flex-col gap-2 p-0 text-sm">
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
          </Block>
        )}

        {detail.bookings.length > 0 && (
          <Block title={t("bookings")}>
            <ul className="flex list-none flex-col gap-1 p-0 text-sm">
              {detail.bookings.map((booking) => (
                <li key={booking.id}>
                  <span dir="auto">{booking.service_name}</span>
                  {", "}
                  <bdi>{when(booking.starts_at, timeZone)}</bdi>
                </li>
              ))}
            </ul>
          </Block>
        )}

        <dl className="grid grid-cols-2 gap-3 text-sm">
          <div>
            <dt className="text-small text-muted-foreground">{t("version")}</dt>
            <dd className="font-medium">
              {detail.version === null ? "–" : t("versionValue", { version: detail.version })}
            </dd>
          </div>
          <div>
            <dt className="text-small text-muted-foreground">{t("cost")}</dt>
            <dd className="font-medium">
              <bdi>{cost(detail.cost_usd)}</bdi>
            </dd>
          </div>
        </dl>

        {detail.other_chats.length > 1 && (
          <Block title={t("otherChats")}>
            <ul className="flex list-none flex-col gap-0.5 p-0 text-sm">
              {detail.other_chats.map((chat) => (
                <li key={chat.conversation_id}>
                  {chat.current ? (
                    <span className="flex min-h-11 items-center gap-2 px-2 font-medium">
                      <bdi>{when(chat.started_at, timeZone)}</bdi>
                      <Badge tone={OUTCOME_TONE[chat.outcome]}>
                        {all(`outcome.${chat.outcome}`)}
                      </Badge>
                      <span className="text-small text-muted-foreground">{t("current")}</span>
                    </span>
                  ) : (
                    <Link
                      href={conversationsPath(businessId, { filter, chat: chat.conversation_id })}
                      scroll={false}
                      className="flex min-h-11 items-center gap-2 rounded-lg px-2 hover:bg-secondary"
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
          </Block>
        )}
      </Card>
    </section>
  );
}
