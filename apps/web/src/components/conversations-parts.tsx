import { useEffect, useId, useRef, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import {
  Badge,
  type BadgeTone,
  cn,
  EmptyState,
  Input,
  StrokeIcon,
  TabLink,
  TabsList,
} from "@aibos/ui";
import type {
  InboxDetail,
  InboxFilter,
  InboxPage,
  InboxRow,
  StaffReply,
} from "../api/conversations";
import { failureWords } from "../chat/failure";
import { QUERY_MAX_CHARS } from "../conversations/constants";
import { conversationsPath } from "../conversations/params";
import {
  deliveryTone,
  deliveryWord,
  hasNumber,
  isWaiting,
  kindWord,
  longNumber,
  timeline,
  whatSaid,
  type CountKey,
} from "../conversations/view";
import { Link } from "../i18n/navigation";
import { ChatAction, ChatNote, AgentBubble } from "./chat-parts";
import { NOT_ANSWERED, SearchStatus, useCustomerSearch } from "./conversations-search";
import { ActionLine, Bubble, Said } from "./playground-parts";

// The pieces of the screen of "שיחות" (T309, after the design's Calls.dc.html, cut down to what exists: no recording, no
// duration, no export, no ₪). Pure drawing: what the person may do is `conversations-screen.tsx`. Everything a customer or
// a person wrote is drawn as TEXT, with `dir="auto"`.

export const OUTCOME_TONE: Record<InboxRow["outcome"], BadgeTone> = {
  paused: "warning",
  staff_answered: "neutral",
  handed_off: "warning",
  booked: "brand",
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

// Who the customer is: the newest name she gave, cut when it is long, beside her masked number, which never is (T367).
export function Who({ name, last4 }: { name: string | null; last4: string | null }) {
  return (
    <span className="flex max-w-full min-w-0 items-baseline gap-2">
      {name !== null && (
        <span dir="auto" data-customer-name className="min-w-0 truncate font-semibold">
          {name}
        </span>
      )}
      <span
        className={cn(
          "shrink-0",
          name === null ? "font-semibold" : "font-normal text-muted-foreground",
        )}
      >
        <Contact last4={last4} />
      </span>
    </span>
  );
}

export function useWhen() {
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

export const COUNT_WORDS = [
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
  const counts = COUNT_WORDS.filter(([key]) => row.counts[key] > 0);
  const current = row.conversation_id === chosen;
  const waiting = isWaiting(row);
  return (
    <li>
      <Link
        href={conversationsPath(businessId, { ...query, chat: row.conversation_id })}
        scroll={false}
        aria-current={current ? "true" : undefined}
        // How the screen finds her row again on the way back from a chat (`conversations/phone.ts`).
        data-contact={row.contact_id}
        data-chat={row.conversation_id}
        data-paused={row.paused ? "true" : undefined}
        data-blocked={row.blocked ? "true" : undefined}
        className={cn(
          "flex min-h-11 flex-col gap-1 rounded-lg border-s-2 border-transparent px-3 py-2.5 text-sm text-foreground transition-[background-color] duration-fast hover:bg-secondary",
          waiting && !row.blocked && "border-warning",
          current && "bg-accent hover:bg-accent",
        )}
      >
        {/* The time keeps the first line; the badge goes under the name when there is no room beside it. */}
        <span className="flex items-baseline gap-2">
          <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
            <Who name={row.customer_name} last4={row.phone_last4} />
            {row.blocked ? (
              <Badge tone="danger">{t("block.badge")}</Badge>
            ) : (
              waiting && <Badge tone="warning">{t("list.waitingBadge")}</Badge>
            )}
          </span>
          <span data-row-time className="shrink-0 text-small text-muted-foreground">
            <bdi>{when(row.last_message_at, timeZone)}</bdi>
          </span>
        </span>
        <span dir="auto" className="line-clamp-2 text-muted-foreground wrap-anywhere">
          {row.last_message_preview ?? t(`kind.${kindWord(row.last_message_kind)}`)}
        </span>
        {/* A waiting row with nothing to count ends at her message. */}
        {(!waiting || row.counts.chats > 1 || counts.length > 0) && (
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-small text-muted-foreground">
            {!waiting && (
              <Badge tone={OUTCOME_TONE[row.outcome]}>{t(`outcome.${row.outcome}`)}</Badge>
            )}
            {row.counts.chats > 1 && <span>{t("counts.chats", { count: row.counts.chats })}</span>}
            {counts.map(([key, word]) => (
              <span key={key}>{t(`counts.${word}`, { count: row.counts[key] })}</span>
            ))}
          </span>
        )}
      </Link>
    </li>
  );
}

const SEARCH_ICON = (
  <StrokeIcon className="pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-muted-foreground">
    <circle cx="7" cy="7" r="4.75" />
    <path d="M10.5 10.5l3.25 3.25" />
  </StrokeIcon>
);

// The list of customers, the workspace's first panel (on the start side): its title is the page's heading. The header
// stays; the rows scroll under it. On a phone it is the whole screen until a chat is opened (T362).
export function ConversationList({
  businessId,
  page,
  query,
  chosen,
  timeZone,
  manage,
  hiddenOnPhone,
  ref,
}: {
  businessId: string;
  // Who may search a whole number; anyone else, its last four digits.
  manage: boolean;
  page: InboxPage;
  query: { filter: InboxFilter; cursor: string | null };
  chosen: string | null;
  timeZone: string;
  // A chat has the phone's screen: the list stays in the page, so what was typed in the search lives on.
  hiddenOnPhone: boolean;
  ref?: React.Ref<HTMLElement>;
}) {
  const t = useTranslations("Conversations");
  const [typed, setTyped] = useState("");
  const searchId = useId();
  const { search, more } = useCustomerSearch(businessId, typed, query.filter, page);
  const searching = typed.trim() !== "";
  // What was found for these words under this tab; while new words are asked, what the ones before found.
  const found = !searching
    ? null
    : search.status !== "off" && search.filter === query.filter
      ? search
      : NOT_ANSWERED;
  // "עוד לקוחות" goes with the last page, and the focus with it: it goes to the first of the rows that came.
  const listed = useRef<HTMLUListElement>(null);
  const moreFrom = useRef<number | null>(null);
  useEffect(() => {
    const from = moreFrom.current;
    if (from === null || search.status === "off" || search.more === "asking") return;
    moreFrom.current = null;
    if (search.next === null && document.activeElement === document.body) {
      listed.current?.querySelectorAll<HTMLElement>("a[data-contact]")[from]?.focus();
    }
  }, [search]);
  const tabs: [InboxFilter, number][] = [
    ["all", page.totals.contacts],
    ["paused", page.totals.waiting],
    ["unanswered", page.totals.unanswered],
    ["blocked", page.totals.blocked],
  ];
  const rows = found === null ? page.rows : found.rows;
  // Everyone who wrote is blocked: "הכול" is empty, and says where they went rather than that nobody wrote.
  const onlyBlocked = page.totals.blocked > 0;
  return (
    <section
      ref={ref}
      tabIndex={-1}
      aria-labelledby="conversations-list"
      data-panel="list"
      className={cn(
        "flex min-w-0 flex-col overflow-hidden rounded-xl border bg-card shadow-xs outline-offset-4 lg:min-h-0",
        hiddenOnPhone && "max-lg:hidden",
      )}
    >
      <div className="flex flex-col gap-3 border-b px-4 pt-4 pb-3">
        <h1 id="conversations-list" className="text-h2">
          {t("title")}
        </h1>
        {(page.totals.contacts > 0 || page.totals.blocked > 0 || typed !== "") && (
          <div role="search" className="relative">
            <label htmlFor={searchId} className="sr-only">
              {t("list.search")}
            </label>
            {SEARCH_ICON}
            <Input
              id={searchId}
              type="search"
              maxLength={QUERY_MAX_CHARS}
              value={typed}
              onChange={(event) => setTyped(event.target.value)}
              placeholder={t("list.searchPlaceholder")}
              className="ps-9"
            />
          </div>
        )}
        <TabsList aria-label={t("list.filtersLabel")} wrap>
          {tabs.map(([filter, count]) => (
            <TabLink
              key={filter}
              asChild
              current={query.filter === filter}
              // Four tabs with counts in a column of 16 to 20 rem: compact, so that in Hebrew they are usually one row. The row
              // wraps (the kit's rule for tabs with counts) and never scrolls: "חסומים" is the only way to a blocked contact and
              // must be in view at any width and in any language (T313, U1).
              className="gap-0.5 px-1 text-caption"
            >
              <Link href={conversationsPath(businessId, { filter })}>
                {t(`list.${filter}`)} <bdi className="text-small tabular-nums">{count}</bdi>
              </Link>
            </TabLink>
          ))}
        </TabsList>
      </div>
      <div className="flex min-h-0 flex-1 flex-col p-2 lg:overflow-y-auto">
        <SearchStatus
          businessId={businessId}
          found={found}
          filter={query.filter}
          blocked={page.totals.blocked}
          lastFourOnly={!manage && longNumber(typed)}
        />
        {found === null && page.rows.length === 0 ? (
          <EmptyState
            titleAs="p"
            title={
              query.filter === "blocked"
                ? t("list.emptyBlockedTitle")
                : query.filter !== "all"
                  ? t("list.emptyFilteredTitle")
                  : onlyBlocked
                    ? t("list.allBlockedTitle", { count: page.totals.blocked })
                    : t("list.emptyTitle")
            }
            description={
              query.filter === "all"
                ? onlyBlocked
                  ? t("list.allBlockedText")
                  : t("list.emptyText")
                : t("list.emptyFilteredText")
            }
            action={
              query.filter === "all" ? (
                onlyBlocked ? (
                  <Link
                    href={conversationsPath(businessId, { filter: "blocked" })}
                    className="text-primary underline"
                  >
                    {t("list.allBlockedLink")}
                  </Link>
                ) : undefined
              ) : (
                <Link href={conversationsPath(businessId)} className="text-primary underline">
                  {t("list.all")}
                </Link>
              )
            }
          />
        ) : (
          rows.length > 0 && (
            <ul
              ref={listed}
              aria-label={t("list.label")}
              aria-busy={found?.status === "searching" || undefined}
              className="flex list-none flex-col gap-0.5 p-0"
            >
              {rows.map((row) => (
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
          )
        )}
        {found !== null && found.next !== null && (
          <div className="mt-auto flex px-3 pt-2 text-small">
            <button
              type="button"
              aria-disabled={found.more === "asking" || undefined}
              onClick={() => {
                moreFrom.current = rows.length;
                more();
              }}
              className="min-h-11 content-center text-primary underline"
            >
              {t("list.next")}
            </button>
          </div>
        )}
        {found === null && (page.next_cursor !== null || query.cursor !== null) && (
          <div className="mt-auto flex flex-wrap gap-4 px-3 pt-2 text-small">
            {query.cursor !== null && (
              <Link
                href={conversationsPath(businessId, { filter: query.filter })}
                className="min-h-11 content-center text-primary underline"
              >
                {t("list.first")}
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
                {t("list.next")}
              </Link>
            )}
          </div>
        )}
      </div>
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
    <li className="flex flex-col gap-1.5" data-entry="staff">
      <AgentBubble name={t("staff")} className="border border-brand/40 bg-card">
        <Said text={reply.text} />
      </AgentBubble>
      <Delivery reply={reply} timeZone={timeZone} />
    </li>
  );
}

// A message she sent while she was blocked (or that was waiting when she was): nobody answered it and nobody will. Her words
// as she wrote them, and a line under them that says so. A voice note or a picture is said in words.
function HeldEntry({
  message,
  timeZone,
}: {
  message: InboxDetail["held_messages"][number];
  timeZone: string;
}) {
  const t = useTranslations("Conversations");
  const when = useWhen();
  return (
    <li className="flex flex-col gap-2" data-entry="held">
      <Bubble who="customer" className="border-border bg-card">
        {message.text !== null ? (
          <Said text={message.text} />
        ) : (
          <p className="text-muted-foreground italic">{t(`kind.${kindWord(message.kind)}`)}</p>
        )}
      </Bubble>
      <time dateTime={message.at} className="-mt-1 self-end text-caption text-muted-foreground">
        <bdi>{when(message.at, timeZone)}</bdi>
      </time>
      <ChatNote>{t("block.heldMark")}</ChatNote>
    </li>
  );
}

function TurnEntry({ turn, timeZone }: { turn: InboxDetail["turns"][number]; timeZone: string }) {
  const t = useTranslations("Conversations.chat");
  const when = useWhen();
  const playground = useTranslations("Playground");
  const said = whatSaid(turn.customer_text);
  const parts = turn.reply?.parts ?? [];
  const texts = parts.flatMap((part) => (part.type === "text" ? [part.text] : []));
  const options = parts.flatMap((part) =>
    part.type === "choices" ? part.options.map((option) => option.label) : [],
  );
  const words = failureWords(turn.failure_code);
  const silent = turn.failure_code === "paused";
  // The salon's greeting, which code put before her first message (T313): drawn in her bubble, as the customer got it.
  const { greeting } = turn;
  return (
    <li className="flex flex-col gap-2" data-entry="turn" data-silent={silent ? "true" : undefined}>
      <Bubble who="customer" className="border-border bg-card">
        {said === "text" ? (
          <Said text={turn.customer_text} />
        ) : (
          <p className="text-muted-foreground italic">
            {said === "non_text" ? t("nonText") : t("lateText")}
          </p>
        )}
      </Bubble>
      <time dateTime={turn.at} className="-mt-1 self-end text-caption text-muted-foreground">
        <bdi>{when(turn.at, timeZone)}</bdi>
      </time>
      {turn.actions.map((action, index) => (
        <ActionLine key={index} action={action} />
      ))}
      {turn.state === "replied" && turn.reply !== null && (
        <>
          <Bubble who="receptionist" className="border border-accent-border bg-accent">
            {(greeting === null ? texts : [greeting, ...texts]).map((text, index) => (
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
      {turn.state === "failed" && greeting !== null && (
        <Bubble who="receptionist" className="border border-accent-border bg-accent">
          <Said text={greeting} />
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
              <TurnEntry key={`t${entry.turn.turn}`} turn={entry.turn} timeZone={timeZone} />
            ) : entry.kind === "held" ? (
              <HeldEntry key={`h${entry.message.id}`} message={entry.message} timeZone={timeZone} />
            ) : (
              <StaffEntry key={entry.reply.id} reply={entry.reply} timeZone={timeZone} />
            ),
          )}
        </ol>
      )}
    </section>
  );
}
