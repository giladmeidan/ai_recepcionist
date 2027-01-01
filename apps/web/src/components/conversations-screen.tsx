"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Badge,
  Button,
  ChatIcon,
  ChevronForwardIcon,
  cn,
  Dialog,
  EmptyState,
  InfoIcon,
  StrokeIcon,
} from "@aibos/ui";
import type { InboxDetail, InboxFilter, InboxPage } from "../api/conversations";
import {
  controlsOf,
  hasNumber,
  headerControl,
  isWaiting,
  lastActivity,
} from "../conversations/view";
import { conversationsPath } from "../conversations/params";
import { NO_DRAFT, type Draft } from "../conversations/reply-key";
import { stillOnItsWay, watchDelivery } from "../conversations/watch";
import {
  atEnd,
  onPhone,
  openChat,
  returnToList,
  showEnd,
  windowAtEnd,
} from "../conversations/phone";
import { getPathname, Link } from "../i18n/navigation";
import {
  BlockedNotice,
  ReplyBox,
  ResumeButton,
  TakeOverButton,
  TakeOverFirstNotice,
  UnsentReply,
  WindowClosedNotice,
  type ChangeDraft,
} from "./conversations-controls";
import { CustomerNumber, useCustomerNumber, type NumberHeld } from "./conversations-number";
import { ConversationDetails } from "./conversations-details";
import { ConversationList, Transcript, useWhen, Who } from "./conversations-parts";

// "שיחות" (T309, the design's Calls; laid out as a workspace by T325): three panels side by side from 1360 px, in reading
// order the customers (one row each, paused ones first), "פרטי שיחה" (the chat's context, `conversations-details.tsx`)
// and the chat itself, which takes the rest of the width: its header with the ONE control of the chat (give it back or
// take it over), the timeline, and the box to write in across its whole width. From 1024 px the details leave the row for
// a dialog opened from the chat's header. Below that (a phone, T362) there is one thing at a time: the list, or the chat
// under a bar with the way back; the page scrolls, not a box in it (`conversations/phone.ts`). Anyone in the business
// reads; only an owner or an administrator writes to a customer, gives a chat back or takes one over (`manage`; the API
// decides again). The page reads everything on the server; an action draws the page again.

export type ConversationsScreenProps = {
  businessId: string;
  timeZone: string;
  // The person may write to customers (owner or administrator).
  manage: boolean;
  page: InboxPage;
  query: { filter: InboxFilter; cursor: string | null };
  chosen: string | null;
  detail: InboxDetail | null;
  detailProblem: "gone" | "error" | null;
  // Draw the page again, if the count can be read first (`conversations-live.tsx`).
  redraw: () => void;
  // What is shown could not be refreshed, or never will be until the person signs in again (T360).
  stale?: "failed" | "signedOut" | null;
};

function Banner({
  detail,
  timeZone,
  manage,
  pressed,
}: {
  detail: InboxDetail;
  timeZone: string;
  manage: boolean;
  // The person pressed something of the screen's since they last typed or pressed elsewhere.
  pressed: React.RefObject<boolean>;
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
  // still has somewhere (a list row, a field) is left alone. A change the screen drew by itself (T360: the customer asked
  // for a person, someone else gave the chat back) moves no focus: only the person's own press does. The parent keys it by
  // the chat, so another chat opened is a fresh start and never a change.
  const region = useRef<HTMLDivElement>(null);
  const shown = useRef(state);
  useEffect(() => {
    if (shown.current === state) return;
    shown.current = state;
    const active = document.activeElement;
    if (state !== "none" && pressed.current && (active === null || active === document.body)) {
      region.current?.focus();
    }
  }, [state, pressed]);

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
  pressed,
  draft,
  onDraft,
  number,
}: {
  number: NumberHeld;
  draft: Draft;
  onDraft: ChangeDraft;
  pressed: React.RefObject<boolean>;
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

  // The newest line is at the bottom: the timeline opens there. What a later draw brings, a new line or a longer one (her
  // reply arriving in a turn that was still running), is followed only when the person is at the end, or wrote it (T360: a
  // person reading further up stays where they are). From `lg` the timeline scrolls in its own box; on a phone the window
  // does (T362).
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useLayoutEffect(() => {
    follow.current = true;
  }, [detail.conversation_id]);
  useLayoutEffect(() => {
    if (!follow.current) return;
    const element = scroller.current;
    if (element !== null) element.scrollTop = element.scrollHeight;
    showEnd(window);
  }, [detail]);
  useEffect(() => {
    const read = () => {
      if (onPhone(window)) follow.current = windowAtEnd(window);
    };
    window.addEventListener("scroll", read, { passive: true });
    return () => window.removeEventListener("scroll", read);
  }, []);

  const waiting = isWaiting(detail);
  return (
    <>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-3">
        {AVATAR}
        {/* A basis, so that the buttons go under the words before they cover them (T360). */}
        <div className="flex min-w-0 flex-1 basis-48 flex-col">
          <h2 className="flex min-w-0 text-h3">
            <span className="sr-only">{t("detail.title")} </span>
            <Who name={detail.customer_name} last4={detail.phone_last4} />
          </h2>
          <p className="flex flex-wrap items-center gap-x-3 text-small text-muted-foreground">
            {detail.blocked && (
              <Badge tone="danger" data-chat-blocked>
                {t("block.badge")}
              </Badge>
            )}
            {!detail.blocked && (
              <span
                data-chat-status={waiting ? "paused" : detail.outcome}
                className={waiting ? "font-medium text-warning" : undefined}
              >
                {waiting ? t("list.waitingBadge") : t(`outcome.${detail.outcome}`)}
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
          {manage && hasNumber(detail.phone_last4) && <CustomerNumber number={number} />}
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
        onScroll={(event) => {
          follow.current = atEnd(event.currentTarget);
        }}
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
      <Banner
        key={detail.conversation_id}
        detail={detail}
        timeZone={timeZone}
        manage={manage}
        pressed={pressed}
      />
      {controls.reply ? (
        <ReplyBox
          key={detail.conversation_id}
          businessId={businessId}
          conversationId={detail.conversation_id}
          draft={draft}
          onDraft={onDraft}
          onSend={() => {
            follow.current = true;
          }}
        />
      ) : (
        draft.text.trim() !== "" && <UnsentReply text={draft.text} />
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
            number={number}
          />
        )}
      </Dialog>
    </>
  );
}

// The bar at the top of the chat on a phone: the way back to the list, and at its other end who the chat is with (the
// heading below says it to a screen reader). Under the line that says the screen is not current, when that one shows.
function BackBar({
  businessId,
  query,
  detail,
}: {
  businessId: string;
  query: { filter: InboxFilter; cursor: string | null };
  // Null when the chat is gone or could not be read.
  detail: InboxDetail | null;
}) {
  const t = useTranslations("Conversations.detail");
  return (
    <div
      data-chat-bar
      data-stuck
      className="sticky top-[var(--not-current,0px)] z-sticky flex items-center justify-between gap-3 border-b bg-card px-2 py-1 lg:hidden"
    >
      <Link
        href={conversationsPath(businessId, query)}
        scroll={false}
        className="flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg px-2 text-sm font-medium text-primary hover:bg-secondary"
      >
        <ChevronForwardIcon className="rotate-180" />
        {t("back")}
      </Link>
      {detail !== null && (
        <span aria-hidden="true" className="flex min-w-0 px-2 text-sm">
          <Who name={detail.customer_name} last4={detail.phone_last4} />
        </span>
      )}
    </div>
  );
}

// Below `lg` the panel is not a scroll container, or nothing in it could stick to the window.
const PANEL =
  "flex min-w-0 flex-col overflow-clip rounded-xl border bg-card shadow-xs lg:min-h-0 lg:overflow-hidden";

// On a phone, room for the bar and the box when the focus scrolls the page to a control of the chat, so that neither covers
// it. A margin on the controls and not a padding on the page, which would move the page when the box itself is focused:
// what is in the bar and in the box (`data-stuck`) is left out, and so is the dialog, which scrolls in itself.
const CLEAR_OF_STICKY =
  "max-lg:[&_:is(a,button,summary,[tabindex]):not([data-stuck]_*,dialog_*,[role=group])]:scroll-mt-[calc(var(--not-current,0px)+4rem)] max-lg:[&_:is(a,button,summary,[tabindex]):not([data-stuck]_*,dialog_*,[role=group])]:scroll-mb-32";

export function ConversationsScreen(props: ConversationsScreenProps) {
  const { businessId, timeZone, manage, page, query, chosen, detail, detailProblem } = props;
  const { redraw, stale } = props;
  const t = useTranslations("Conversations");
  const locale = useLocale();
  // What is written and not sent, one per chat, in memory only (T360): never stored in the browser.
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const pressed = useRef(false);
  const number = useCustomerNumber(businessId, detail?.conversation_id ?? null);
  const elsewhere = () => {
    pressed.current = false;
  };

  // A reply that is still on its way moves forward in front of the owner: the page is drawn again until it is not.
  // When the watch gives up with a reply still on its way, the page says so (`stalled`): from then on only the slower draw
  // of the open screen moves it (T360).
  const waiting = detail !== null && stillOnItsWay(detail.staff_replies);
  const [stalled, setStalled] = useState(false);
  useEffect(() => {
    if (!waiting) return;
    const stop = watchDelivery(redraw, { onStop: () => setStalled(true) });
    return () => {
      stop();
      setStalled(false); // another reply on its way later starts the count again
    };
  }, [waiting, redraw]);

  // T327: no chat opens by itself. Until one is chosen the details panel is not drawn and the chat's place is no card, only
  // a soft line on the page's own background (on a phone, nothing at all).
  const open = detail !== null;
  // The chat that has the panel, one that is gone or could not be read included: on a phone, what is on the screen (T362).
  const shown = open || detailProblem !== null ? chosen : null;
  const listRef = useRef<HTMLElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  // Where the list was scrolled to, noted while it is on the screen: once the chat has taken its place the browser has
  // already moved the window. Kept per filter and page of the list. Noted on a scroll, and when the list is drawn (the
  // first time, or under another filter or page): a list nobody scrolls has a place too.
  const listView = `${query.filter} ${query.cursor ?? ""}`;
  const onScreen = useRef<string | null>(null);
  const listPlace = useRef<{ view: string; top: number } | null>(null);
  useLayoutEffect(() => {
    onScreen.current = shown === null ? listView : null;
  }, [shown, listView]);
  const notePlace = useCallback(() => {
    if (onScreen.current !== null && onPhone(window)) {
      listPlace.current = { view: onScreen.current, top: window.scrollY };
    }
  }, []);
  useEffect(() => {
    window.addEventListener("scroll", notePlace, { passive: true });
    return () => window.removeEventListener("scroll", notePlace);
  }, [notePlace]);
  // Passive, so after every layout effect of the commit: on the way back from a chat the place has been read and put back
  // by then (the effect below), and what is noted is where the window really is.
  useEffect(() => notePlace(), [shown, listView, notePlace]);
  // A phone moves between the two: into a chat at its end, back to the list where it was.
  const last = useRef<{ chat: string | null; contact: string | null } | null>(null);
  const contact = detail?.contact_id ?? null;
  useLayoutEffect(() => {
    const before = last.current;
    last.current = {
      chat: shown,
      contact: contact ?? (before?.chat === shown ? before.contact : null),
    };
    if (before?.chat === shown) return;
    if (shown !== null) {
      // Opened by its address: only the end is shown, the focus stays where a fresh page has it.
      if (before === null) showEnd(window);
      else openChat(window, panelRef.current);
    } else if (before !== null && before.chat !== null) {
      const place = listPlace.current;
      returnToList(window, listRef.current, {
        top: place?.view === listView ? place.top : null,
        contactId: before.contact,
        chatId: before.chat,
      });
    }
  }, [shown, contact, listView]);

  // On a phone the line that says the screen is not current sticks to the top of the window, and so does the chat's bar:
  // the bar is told how much room the line takes.
  const lineRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    const line = lineRef.current;
    if (line === null) return;
    const observer = new ResizeObserver(() => {
      // Its own place from the top (`top-2`) and as much again under it.
      const room = line.offsetHeight === 0 ? 0 : line.offsetHeight + 16;
      line.parentElement?.style.setProperty("--not-current", `${room}px`);
    });
    observer.observe(line);
    return () => observer.disconnect();
  }, []);
  return (
    // As tall as the window from `lg`, so that a line above the workspace takes its room from it and not from the page.
    <main
      className="flex flex-col gap-3 lg:h-[calc(100dvh-4rem)] lg:min-h-[36rem]"
      onPointerDownCapture={elsewhere}
      onKeyDownCapture={elsewhere}
      onSubmitCapture={() => {
        pressed.current = true;
      }}
    >
      {!manage && <p className="text-sm text-muted-foreground">{t("viewerOnly")}</p>}
      {/* Sticky on a phone, where the chat being written in is far below the top. */}
      <p
        ref={lineRef}
        role="status"
        data-not-current
        className="rounded-lg bg-warning-soft px-3 py-2 text-sm text-warning empty:hidden max-lg:sticky max-lg:top-2 max-lg:z-10"
      >
        {stale === "failed" ? t("notCurrent") : null}
        {stale === "signedOut" ? (
          <>
            {t("signedOut")}{" "}
            {/* A plain anchor: the full load runs every check again, and they send the person to sign in. */}
            <a
              href={getPathname({
                href: conversationsPath(businessId, { ...query, chat: chosen }),
                locale,
              })}
              className="font-medium underline"
            >
              {t("signInAgain")}
            </a>
          </>
        ) : null}
      </p>
      <div
        data-workspace
        className={cn(
          "grid gap-4 lg:min-h-0 lg:flex-1 lg:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)] lg:grid-rows-[minmax(0,1fr)]",
          open && "min-[85rem]:grid-cols-[minmax(16rem,20rem)_minmax(16rem,18rem)_minmax(0,1fr)]",
        )}
      >
        <ConversationList
          ref={listRef}
          hiddenOnPhone={shown !== null}
          businessId={businessId}
          page={page}
          query={query}
          chosen={chosen}
          timeZone={timeZone}
          manage={manage}
        />
        {open && (
          <section
            aria-labelledby="conversation-details"
            data-panel="details"
            className={cn(PANEL, "hidden p-4 min-[85rem]:flex min-[85rem]:overflow-y-auto")}
          >
            <ConversationDetails
              businessId={businessId}
              detail={detail}
              rows={page.rows}
              timeZone={timeZone}
              manage={manage}
              filter={query.filter}
              number={number}
              headingId="conversation-details"
            />
          </section>
        )}
        <section
          ref={panelRef}
          tabIndex={-1}
          aria-label={t("detail.label")}
          data-panel="chat"
          data-empty={open || detailProblem !== null ? undefined : "true"}
          className={cn(
            "outline-offset-4",
            CLEAR_OF_STICKY,
            open || detailProblem !== null
              ? PANEL
              : "hidden min-w-0 flex-col items-center justify-center lg:flex",
          )}
        >
          {(open || detailProblem !== null) && (
            <BackBar
              businessId={businessId}
              query={{ filter: query.filter, cursor: query.cursor }}
              detail={detail}
            />
          )}
          {open ? (
            <Chat
              stalled={stalled && waiting}
              businessId={businessId}
              timeZone={timeZone}
              manage={manage}
              detail={detail}
              rows={page.rows}
              filter={query.filter}
              pressed={pressed}
              number={number}
              draft={drafts[detail.conversation_id] ?? NO_DRAFT}
              onDraft={(change) =>
                setDrafts((all) => ({
                  ...all,
                  [detail.conversation_id]: change(all[detail.conversation_id] ?? NO_DRAFT),
                }))
              }
            />
          ) : detailProblem !== null ? (
            <div className="p-4">
              <Alert tone={detailProblem === "gone" ? "warning" : "danger"} role="alert">
                {t(`detail.${detailProblem}`)}
              </Alert>
            </div>
          ) : (
            <EmptyState
              titleAs="p"
              icon={<ChatIcon />}
              title={t(page.rows.length > 0 ? "detail.choose" : "detail.none")}
            />
          )}
        </section>
      </div>
    </main>
  );
}
