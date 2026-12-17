"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { Alert, Badge, Button, cn, Dialog, EmptyState, InfoIcon, StrokeIcon } from "@aibos/ui";
import type { InboxDetail, InboxFilter, InboxPage } from "../api/conversations";
import { CHAT_PARAM } from "../conversations/params";
import { controlsOf, headerControl, lastActivity, timeline } from "../conversations/view";
import { stillOnItsWay, watchDelivery } from "../conversations/watch";
import { revealOnPhone } from "../simulation/reveal";
import {
  BlockedNotice,
  ReplyBox,
  ResumeButton,
  TakeOverButton,
  TakeOverFirstNotice,
  WindowClosedNotice,
} from "./conversations-controls";
import { ConversationDetails } from "./conversations-details";
import { Contact, ConversationList, Transcript, useWhen } from "./conversations-parts";

// "שיחות" (T309, the design's Calls; laid out as a workspace by T325): three panels side by side from 1360 px, in reading
// order the customers (one row each, paused ones first), "פרטי שיחה" (the chat's context, `conversations-details.tsx`)
// and the chat itself, which takes the rest of the width: its header with the ONE control of the chat (give it back or
// take it over), the timeline, and the box to write in across its whole width. From 1024 px the details leave the row for
// a dialog opened from the chat's header; on a phone the list, then the chat, as T309 built it. Anyone in the business
// reads; only an owner or an administrator writes to a customer, gives a chat back or takes one over (`manage`; the API
// decides again). The page reads everything on the server; an action draws the page again.

export type ConversationsScreenProps = {
  businessId: string;
  timeZone: string;
  // The person may write to customers (owner or administrator).
  manage: boolean;
  page: InboxPage;
  query: { filter: InboxFilter; cursor: string | null };
  // True when the address names the chat (a choice, and not the first row by default).
  explicit: boolean;
  chosen: string | null;
  detail: InboxDetail | null;
  detailProblem: "gone" | "error" | null;
};

function Banner({
  detail,
  timeZone,
  manage,
}: {
  detail: InboxDetail;
  timeZone: string;
  manage: boolean;
}) {
  const t = useTranslations("Conversations.banner");
  const format = useFormatter();
  const until =
    detail.window_closes_at === null
      ? null
      : format.dateTime(new Date(detail.window_closes_at), {
          day: "numeric",
          month: "short",
          hour: "2-digit",
          minute: "2-digit",
          timeZone,
        });
  // A blocked contact's chat says one thing: that she is blocked (the notice under the chat). Neither the pause she was in
  // nor a give-back is said until the block is lifted (T321).
  const state = detail.blocked
    ? "none"
    : detail.paused
      ? "paused"
      : detail.resumed
        ? "resumed"
        : "none";

  // The banner is the answer to "give it back" and "take over": the button the person pressed goes with the change (its
  // form is no longer drawn), and the focus would fall to the top of the page and nothing would be said. So the region is
  // always in the page (a live region must be there before it is filled to be announced, `role="status"`), and when the
  // state changes under a focus that was lost, the focus goes to it, where a screen reader reads it. A focus the person
  // still has somewhere (a list row, a field) is left alone. The parent keys it by the chat, so another chat opened is
  // a fresh start and never a change.
  const region = useRef<HTMLDivElement>(null);
  const shown = useRef(state);
  useEffect(() => {
    if (shown.current === state) return;
    shown.current = state;
    const active = document.activeElement;
    if (state !== "none" && (active === null || active === document.body)) {
      region.current?.focus();
    }
  }, [state]);

  return (
    <div
      ref={region}
      role="status"
      tabIndex={-1}
      data-slot="chat-banner"
      className="mx-4 my-3 rounded-xl outline-offset-4 empty:hidden"
    >
      {state === "paused" && (
        <Alert tone="warning" title={t("pausedTitle")} data-banner="paused">
          {detail.window_open && until !== null ? t("windowOpen", { time: until }) : null}
          {!manage && <p className="mt-1.5 text-muted-foreground">{t("viewerNote")}</p>}
        </Alert>
      )}
      {state === "resumed" && (
        <Alert tone="info" data-banner="resumed">
          {t("resumed")}
        </Alert>
      )}
    </div>
  );
}

// The decorative avatar of the chat's header: no photo or name exists, so a neutral figure.
const AVATAR = (
  <span
    aria-hidden="true"
    className="flex size-10 shrink-0 items-center justify-center rounded-full bg-secondary text-muted-foreground"
  >
    <StrokeIcon className="size-5">
      <circle cx="8" cy="5.5" r="2.75" />
      <path d="M2.75 14c.6-2.9 2.7-4.5 5.25-4.5s4.65 1.6 5.25 4.5" />
    </StrokeIcon>
  </span>
);

// The details are beside the chat from 1360 px (`min-[85rem]:`, in rem so it sorts after `lg:`; written out in full where used so Tailwind sees it);
// below it they open in a dialog from the chat's header.

function Chat({
  stalled,
  businessId,
  timeZone,
  manage,
  detail,
  rows,
  filter,
}: {
  stalled: boolean;
  businessId: string;
  timeZone: string;
  manage: boolean;
  detail: InboxDetail;
  rows: InboxPage["rows"];
  filter: InboxFilter;
}) {
  const t = useTranslations("Conversations");
  const when = useWhen();
  const controls = controlsOf(detail, manage);
  const control = headerControl(controls);
  const [details, setDetails] = useState(false);

  // The newest line is at the bottom: the timeline opens there, and stays there when a line is added.
  const scroller = useRef<HTMLDivElement>(null);
  const lines = timeline(detail).length;
  useEffect(() => {
    const element = scroller.current;
    if (element !== null) element.scrollTop = element.scrollHeight;
  }, [detail.conversation_id, lines]);

  return (
    <>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-3">
        {AVATAR}
        <div className="flex min-w-0 flex-1 flex-col">
          <h2 className="text-h3">
            <span className="sr-only">{t("detail.title")} </span>
            <Contact last4={detail.phone_last4} />
          </h2>
          <p className="flex flex-wrap items-center gap-x-3 text-small text-muted-foreground">
            {detail.blocked && (
              <Badge tone="danger" data-chat-blocked>
                {t("block.badge")}
              </Badge>
            )}
            {!detail.blocked && (
              <span
                data-chat-status={detail.paused ? "paused" : detail.outcome}
                className={detail.paused ? "font-medium text-warning" : undefined}
              >
                {detail.paused ? t("list.waitingBadge") : t(`outcome.${detail.outcome}`)}
              </span>
            )}
            <span>
              {t("chatHeader.lastActivity", {
                time: when(lastActivity(detail), timeZone),
              })}
            </span>
          </p>
        </div>
        <div className="flex flex-wrap items-start gap-2">
          <Button
            type="button"
            variant="ghost"
            className="min-h-11 gap-1.5 min-[85rem]:hidden"
            aria-haspopup="dialog"
            onClick={() => setDetails(true)}
          >
            <InfoIcon className="size-4" />
            {t("details.title")}
          </Button>
          {control === "resume" && (
            <ResumeButton businessId={businessId} conversationId={detail.conversation_id} />
          )}
          {control === "takeOver" && (
            <TakeOverButton businessId={businessId} conversationId={detail.conversation_id} />
          )}
        </div>
      </header>
      <div
        ref={scroller}
        tabIndex={0}
        role="group"
        aria-label={t("detail.transcript")}
        className="flex flex-1 flex-col gap-3 bg-background px-4 py-4 outline-offset-[-2px] lg:min-h-0 lg:overflow-y-auto"
      >
        <Transcript detail={detail} timeZone={timeZone} />
        <p role="status" className="text-small text-muted-foreground empty:hidden">
          {stalled ? t("detail.stalled") : null}
        </p>
      </div>
      <Banner key={detail.conversation_id} detail={detail} timeZone={timeZone} manage={manage} />
      {controls.reply && (
        <ReplyBox businessId={businessId} conversationId={detail.conversation_id} />
      )}
      {controls.windowClosedNotice && <WindowClosedNotice />}
      {manage && (
        <BlockedNotice
          businessId={businessId}
          conversationId={detail.conversation_id}
          blocked={controls.blockedNotice}
        />
      )}
      {control === "takeOver" && <TakeOverFirstNotice />}
      <Dialog
        open={details}
        onClose={() => setDetails(false)}
        title={t("details.title")}
        actions={
          <Button type="button" variant="secondary" onClick={() => setDetails(false)}>
            {t("details.close")}
          </Button>
        }
      >
        {details && (
          <ConversationDetails
            businessId={businessId}
            detail={detail}
            rows={rows}
            timeZone={timeZone}
            manage={manage}
            filter={filter}
          />
        )}
      </Dialog>
    </>
  );
}

const PANEL =
  "flex min-w-0 flex-col overflow-hidden rounded-xl border bg-card shadow-xs lg:min-h-0";

export function ConversationsScreen(props: ConversationsScreenProps) {
  const { businessId, timeZone, manage, page, query, chosen, detail, detailProblem } = props;
  const t = useTranslations("Conversations");
  const router = useRouter();

  // A reply that is still on its way moves forward in front of the owner: the page is drawn again until it is not.
  // When the watch gives up with a reply still on its way, the page says so (`stalled`), so nobody waits on a status that
  // no longer moves by itself; the next draw of the page (any press, a reload) starts it again.
  const waiting = detail !== null && stillOnItsWay(detail.staff_replies);
  const [stalled, setStalled] = useState(false);
  useEffect(() => {
    if (!waiting) return;
    const stop = watchDelivery(() => router.refresh(), { onStop: () => setStalled(true) });
    return () => {
      stop();
      setStalled(false); // another reply on its way later starts the count again
    };
  }, [waiting, router]);

  // The chat opened by default (the first row) is written into the address, so it stays the one on the screen when the list
  // moves under it: giving a paused chat back takes it out of the top of the list, and the owner must still see that chat
  // say "returned", not another one. Through the router, as the calendar card does (a `history.replaceState` alone is undone
  // by the next refresh); no new history entry.
  useEffect(() => {
    if (props.explicit || chosen === null) return;
    const url = new URL(window.location.href);
    url.searchParams.set(CHAT_PARAM, chosen);
    router.replace(`${url.pathname}${url.search}`, { scroll: false });
  }, [props.explicit, chosen, router]);

  // Choosing a row on a phone brings its chat into view (the chat is under the whole list there), as the simulation does.
  const panelRef = useRef<HTMLElement>(null);
  const was = useRef(chosen);
  useEffect(() => {
    if (was.current === chosen) return;
    was.current = chosen;
    if (props.explicit && chosen !== null) {
      revealOnPhone(
        panelRef.current,
        (media) => window.matchMedia(media),
        window.matchMedia("(prefers-reduced-motion: reduce)").matches,
      );
    }
  }, [chosen, props.explicit]);

  return (
    <main className="flex flex-col gap-3">
      {!manage && <p className="text-sm text-muted-foreground">{t("viewerOnly")}</p>}
      <div
        data-workspace
        className="grid gap-4 lg:h-[calc(100dvh-4rem)] lg:min-h-[36rem] lg:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)] min-[85rem]:grid-cols-[minmax(16rem,20rem)_minmax(16rem,18rem)_minmax(0,1fr)]"
      >
        <ConversationList
          businessId={businessId}
          page={page}
          query={query}
          chosen={chosen}
          timeZone={timeZone}
        />
        <section
          aria-labelledby="conversation-details"
          data-panel="details"
          className={cn(PANEL, "hidden p-4 min-[85rem]:flex min-[85rem]:overflow-y-auto")}
        >
          {detail !== null ? (
            <ConversationDetails
              businessId={businessId}
              detail={detail}
              rows={page.rows}
              timeZone={timeZone}
              manage={manage}
              filter={query.filter}
              headingId="conversation-details"
            />
          ) : (
            <>
              <h2 id="conversation-details" className="text-h3">
                {t("details.title")}
              </h2>
              <p className="mt-3 text-sm text-muted-foreground">{t("details.none")}</p>
            </>
          )}
        </section>
        <section
          ref={panelRef}
          tabIndex={-1}
          aria-label={t("detail.label")}
          data-panel="chat"
          className={cn(PANEL, "outline-offset-4")}
        >
          {detail !== null ? (
            <Chat
              stalled={stalled && waiting}
              businessId={businessId}
              timeZone={timeZone}
              manage={manage}
              detail={detail}
              rows={page.rows}
              filter={query.filter}
            />
          ) : detailProblem !== null ? (
            <div className="p-4">
              <Alert tone={detailProblem === "gone" ? "warning" : "danger"} role="alert">
                {t(`detail.${detailProblem}`)}
              </Alert>
            </div>
          ) : (
            <EmptyState titleAs="p" title={t("detail.none")} />
          )}
        </section>
      </div>
    </main>
  );
}
