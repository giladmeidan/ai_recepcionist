"use client";

import { useEffect, useRef, useState } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Badge,
  Button,
  ChatIcon,
  cn,
  Dialog,
  EmptyState,
  InfoIcon,
  StrokeIcon,
} from "@aibos/ui";
import type { InboxDetail, InboxFilter, InboxPage } from "../api/conversations";
import { controlsOf, headerControl, isWaiting, lastActivity } from "../conversations/view";
import { conversationsPath } from "../conversations/params";
import { NO_DRAFT, type Draft } from "../conversations/reply-key";
import { stillOnItsWay, watchDelivery } from "../conversations/watch";
import { getPathname } from "../i18n/navigation";
import { revealOnPhone } from "../simulation/reveal";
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
}: {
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
  // person reading further up stays where they are).
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useEffect(() => {
    follow.current = true;
  }, [detail.conversation_id]);
  useEffect(() => {
    const element = scroller.current;
    if (element !== null && follow.current) element.scrollTop = element.scrollHeight;
  }, [detail]);

  const waiting = isWaiting(detail);
  return (
    <>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-3">
        {AVATAR}
        {/* A basis, so that the buttons go under the words before they cover them (T360). */}
        <div className="flex min-w-0 flex-1 basis-48 flex-col">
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
          const { scrollHeight, scrollTop, clientHeight } = event.currentTarget;
          follow.current = scrollHeight - scrollTop - clientHeight <= AT_END_PX;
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
          />
        )}
      </Dialog>
    </>
  );
}

// How close to the end of the transcript still counts as reading the end.
const AT_END_PX = 40;

const PANEL =
  "flex min-w-0 flex-col overflow-hidden rounded-xl border bg-card shadow-xs lg:min-h-0";

export function ConversationsScreen(props: ConversationsScreenProps) {
  const { businessId, timeZone, manage, page, query, chosen, detail, detailProblem } = props;
  const { redraw, stale } = props;
  const t = useTranslations("Conversations");
  const locale = useLocale();
  // What is written and not sent, one per chat, in memory only (T360): never stored in the browser.
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const pressed = useRef(false);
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

  // Choosing a row on a phone brings its chat into view (the chat is under the whole list there), as the simulation does.
  const panelRef = useRef<HTMLElement>(null);
  const was = useRef(chosen);
  useEffect(() => {
    if (was.current === chosen) return;
    was.current = chosen;
    if (chosen !== null) {
      revealOnPhone(
        panelRef.current,
        (media) => window.matchMedia(media),
        window.matchMedia("(prefers-reduced-motion: reduce)").matches,
      );
    }
  }, [chosen]);

  // T327: no chat opens by itself. Until one is chosen the details panel is not drawn and the chat's place is no card, only
  // a soft line on the page's own background (on a phone, where the chat is under the list, nothing at all).
  const open = detail !== null;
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
          businessId={businessId}
          page={page}
          query={query}
          chosen={chosen}
          timeZone={timeZone}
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
            open || detailProblem !== null
              ? PANEL
              : "hidden min-w-0 flex-col items-center justify-center lg:flex",
          )}
        >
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
