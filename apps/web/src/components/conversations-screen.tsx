"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { Alert, Card, EmptyState, PageHeader } from "@aibos/ui";
import type { InboxDetail, InboxFilter, InboxPage } from "../api/conversations";
import { CHAT_PARAM } from "../conversations/params";
import { controlsOf } from "../conversations/view";
import { stillOnItsWay, watchDelivery } from "../conversations/watch";
import { revealOnPhone } from "../simulation/reveal";
import { ChatBar } from "./chat-parts";
import {
  ReplyBox,
  ResumeButton,
  TakeOverButton,
  WindowClosedNotice,
} from "./conversations-controls";
import { Contact, ConversationList, OutcomeCard, Transcript } from "./conversations-parts";

// "שיחות" (T309, the design's Calls): the customers who wrote on WhatsApp, one row each with paused ones first, the
// chat opened (the transcript, with what the team wrote and how far it got), and what happened in it. Anyone in the
// business reads; only an owner or an administrator writes to a customer, gives a chat back or takes one over
// (`manage`; the API decides again). The page reads everything on the server; an action draws the page again.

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
  const state = detail.paused ? "paused" : detail.resumed ? "resumed" : "none";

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
      className="rounded-xl outline-offset-4 empty:hidden"
    >
      {state === "paused" && (
        <Alert tone="warning" title={t("pausedTitle")} data-banner="paused">
          {t("pausedText")}
          {detail.window_open && until !== null && <> {t("windowOpen", { time: until })}</>}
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

function Detail({
  stalled,
  businessId,
  timeZone,
  manage,
  detail,
  filter,
}: {
  stalled: boolean;
  businessId: string;
  timeZone: string;
  manage: boolean;
  detail: InboxDetail;
  filter: InboxFilter;
}) {
  const t = useTranslations("Conversations.detail");
  const format = useFormatter();
  const controls = controlsOf(detail, manage);
  return (
    <div className="flex flex-col gap-4">
      <Card className="flex flex-col gap-4 p-0">
        <ChatBar>
          <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3 gap-y-0.5">
            <h2 className="text-h3">
              {t("title")} <Contact last4={detail.phone_last4} />
            </h2>
            <span className="text-small text-muted-foreground">
              {t("started", {
                time: format.dateTime(new Date(detail.started_at), {
                  day: "numeric",
                  month: "short",
                  hour: "2-digit",
                  minute: "2-digit",
                  timeZone,
                }),
              })}
            </span>
          </div>
        </ChatBar>
        <div className="flex flex-col gap-4 px-4.5 pb-4.5">
          <Banner
            key={detail.conversation_id}
            detail={detail}
            timeZone={timeZone}
            manage={manage}
          />
          <Transcript detail={detail} timeZone={timeZone} />
          <p role="status" className="text-small text-muted-foreground empty:hidden">
            {stalled ? t("stalled") : null}
          </p>
          {controls.reply && (
            <ReplyBox businessId={businessId} conversationId={detail.conversation_id} />
          )}
          {controls.windowClosedNotice && <WindowClosedNotice />}
          {controls.resume && (
            <ResumeButton businessId={businessId} conversationId={detail.conversation_id} />
          )}
          {controls.takeOver && (
            <TakeOverButton businessId={businessId} conversationId={detail.conversation_id} />
          )}
        </div>
      </Card>
      <OutcomeCard businessId={businessId} detail={detail} timeZone={timeZone} filter={filter} />
    </div>
  );
}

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
    <main className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("lead")} />
      {!manage && <p className="text-sm text-muted-foreground">{t("viewerOnly")}</p>}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] lg:items-start">
        <ConversationList
          businessId={businessId}
          page={page}
          query={query}
          chosen={chosen}
          timeZone={timeZone}
        />
        <section
          ref={panelRef}
          tabIndex={0}
          aria-label={t("detail.label")}
          className="min-w-0 outline-offset-4 lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto"
        >
          {detail !== null ? (
            <Detail
              stalled={stalled && waiting}
              businessId={businessId}
              timeZone={timeZone}
              manage={manage}
              detail={detail}
              filter={query.filter}
            />
          ) : detailProblem !== null ? (
            <Alert tone={detailProblem === "gone" ? "warning" : "danger"} role="alert">
              {t(`detail.${detailProblem}`)}
            </Alert>
          ) : (
            <Card>
              <EmptyState titleAs="p" title={t("detail.none")} />
            </Card>
          )}
        </section>
      </div>
    </main>
  );
}
