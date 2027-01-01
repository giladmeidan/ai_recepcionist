"use client";

import { useFormatter, useTranslations } from "next-intl";
import { Badge, Button, cn } from "@aibos/ui";
import { actionWords } from "../chat/action-words";
import { describeFact, type FactDescription, type FactValue } from "../chat/facts";
import { failureWords, type FailureCode } from "../chat/failure";
import type { Chat, Pending } from "../chat/state";
import type { ActionRecord, TurnView } from "../chat/sse";
import { AgentBubble, ChatAction, ChatBar, ChatProblem, OwnerBubble } from "./chat-parts";

// The pieces of the playground's transcript, in the design's pattern (Simulation.dc.html: a chat with the
// receptionist's actions between the bubbles, and "technical details" folded away) and the setup screen's chat
// look (`chat-parts.tsx`, T219): the customer's bubble on the soft cobalt fill, the receptionist's on the neutral one
// with her name above it.
// Everything the customer or the model wrote is rendered as TEXT (never as markup), with `dir="auto"` so a
// Latin name inside Hebrew, or the other way round, starts at the right edge.
const TEXT = "whitespace-pre-line wrap-anywhere";

// A phone number, a time range or a date inside a Hebrew line: digits joined by marks such as `-` and `:`.
// The marks have no direction of their own, so in a right-to-left line the parts change places ("03-000--0000",
// "18:00-09:00") and a line break can fall inside. Each run is kept together, left to right. Bounded, so a long
// row of digits still wraps.
const NUMBER_RUN = /(\+\d{6,15}|\+?\d{1,10}(?:[-–:./]\d{1,10}){1,4})/;

export function Said({ text, className }: { text: string; className?: string }) {
  return (
    <p dir="auto" className={cn(TEXT, className)}>
      {text.split(NUMBER_RUN).map((piece, index) =>
        // `split` with one group puts the matches at the odd places.
        index % 2 === 1 ? (
          <bdi key={index} dir="ltr" className="whitespace-nowrap">
            {piece}
          </bdi>
        ) : (
          piece
        ),
      )}
    </p>
  );
}

export function Bubble({
  who,
  children,
  className,
}: {
  who: "customer" | "receptionist";
  children: React.ReactNode;
  className?: string;
}) {
  const t = useTranslations("Playground");
  return who === "customer" ? (
    <OwnerBubble who={t(who)} className={className}>
      {children}
    </OwnerBubble>
  ) : (
    // The design's label above the receptionist's bubble ("Simulation": the agent's name in the accent).
    <AgentBubble name={t(who)} className={className}>
      {children}
    </AgentBubble>
  );
}

const ICON = {
  width: 14,
  height: 14,
  viewBox: "0 0 16 16",
  strokeWidth: 1.5,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  className: "fill-none stroke-current",
  "aria-hidden": true,
} as const;

// What a tool did, from the stored record: a line with its words, a small status pill and, folded, the
// technical details. The record has no name, phone or text (the API never stores them in it), so there are
// none to show.
export function ActionLine({ action }: { action: ActionRecord }) {
  const t = useTranslations("Playground");
  const words = actionWords(action.result);
  const handoff = action.result === "handed_off";
  const technical = `${action.tool}.v${action.version} → ${action.result}${action.repeat ? " repeat" : ""}`;
  return (
    <ChatAction
      icon={
        <svg {...ICON} className={cn(ICON.className, handoff ? "text-warning" : "text-brand")}>
          <path d="M9 2L4 9h4l-1 5 5-7H8z" />
        </svg>
      }
      status={
        words !== "other" && (
          // Done is the cobalt pair with a check (no green); handed over is amber. The words say it too.
          <Badge tone={handoff ? "warning" : "success"} check={!handoff}>
            {t(`actions.status.${words}`)}
          </Badge>
        )
      }
      details={
        <details className="text-caption text-muted-foreground">
          <summary className="min-h-11 cursor-pointer py-3.5">{t("actions.technical")}</summary>
          <div
            dir="ltr"
            className="mt-1.5 rounded-md border bg-card px-2.5 py-2 text-start font-mono text-caption wrap-anywhere text-foreground"
          >
            {technical}
          </div>
        </details>
      }
    >
      {t(`actions.${words}`)}
      {action.repeat && <> {t("actions.repeat")}</>}
    </ChatAction>
  );
}

function Value({ value }: { value: FactValue }) {
  const t = useTranslations("Playground.facts");
  const categories = useTranslations("Categories");
  const format = useFormatter();
  switch (value.kind) {
    case "text":
      return <span dir="auto">{value.text}</span>;
    case "ltr":
      return <bdi dir="ltr">{value.text}</bdi>;
    case "date":
      // The day, not an instant: read as UTC and shown in UTC, so no time zone moves it.
      return (
        <bdi>
          {format.dateTime(new Date(`${value.date}T00:00:00Z`), {
            dateStyle: "medium",
            timeZone: "UTC",
          })}
        </bdi>
      );
    case "yesno":
      return t(value.yes ? "yes" : "no");
    case "minutes":
      return t("minutes", { minutes: value.minutes });
    case "day":
      return t(`days.${value.day}`);
    case "topic":
      return t(`topics.${value.topic}`);
    case "category":
      return categories(value.category);
    case "price": {
      const amount =
        value.amount === null
          ? ""
          : format.number(value.amount, {
              style: "currency",
              currency: "ILS",
              minimumFractionDigits: Number.isInteger(value.amount) ? 0 : 2,
            });
      return <bdi>{t(`price.${value.price}`, { amount })}</bdi>;
    }
  }
}

// A reply may stand on many entries (a whole price list, up to about 40). Up to this many they are shown
// open, one after the other; beyond it each is one folded line, its section and its first value, so the list
// stays short enough to scroll past and each entry opens on its own. The page scrolls, not the list: a scroll
// box inside the page is a trap on a touch screen.
const COMPACT_FROM = 6;

function FactRows({ fact }: { fact: FactDescription }) {
  const t = useTranslations("Playground.facts");
  return (
    <dl className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-small">
      {fact.rows.map((row) => (
        <div key={row.field} className="contents">
          <dt className="text-muted-foreground">{t(`fields.${row.field}`)}</dt>
          <dd className="text-foreground wrap-anywhere">
            <Value value={row.value} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

function FactEntry({ fact, compact }: { fact: FactDescription; compact: boolean }) {
  const t = useTranslations("Playground.facts");
  const first = fact.rows[0];
  if (compact) {
    return (
      <li className="rounded-md border bg-card px-3">
        <details>
          <summary className="min-h-11 cursor-pointer py-3 text-small">
            <span className="font-medium text-foreground">{t(`sections.${fact.section}`)}</span>
            {first !== undefined && (
              <span className="text-muted-foreground">
                {" · "}
                <Value value={first.value} />
              </span>
            )}
          </summary>
          <div className="pb-2.5">
            <FactRows fact={fact} />
          </div>
        </details>
      </li>
    );
  }
  return (
    <li className="rounded-md border bg-card px-3 py-2">
      <div className="text-caption font-medium text-foreground">
        {t(`sections.${fact.section}`)}
      </div>
      <FactRows fact={fact} />
    </li>
  );
}

// "Facts used", under a reply: the entries of the pinned version the reply stands on, by section and
// field in words. Nothing when it used none. Folded as a whole, and compact when there are many.
export function FactsUsed({ turn }: { turn: TurnView }) {
  const t = useTranslations("Playground.facts");
  const facts = (turn.facts_used ?? []).map(describeFact);
  if (facts.length === 0) return null;
  const compact = facts.length > COMPACT_FROM;
  return (
    <details className="text-small text-muted-foreground">
      <summary className="min-h-11 cursor-pointer py-3">
        {t("summary", { count: facts.length })}
      </summary>
      <ul className="mt-1.5 flex flex-col gap-1.5">
        {facts.map((fact, index) => (
          <FactEntry key={index} fact={fact} compact={compact} />
        ))}
      </ul>
    </details>
  );
}

function TypingBubble({ label }: { label: string }) {
  return (
    <Bubble who="receptionist" className="text-muted-foreground">
      {label}
    </Bubble>
  );
}

export function FailureNotice({
  code,
  onTryAgain,
}: {
  code: FailureCode | null | undefined;
  // Only the last turn, and only while nothing else is running.
  onTryAgain: (() => void) | null;
}) {
  const t = useTranslations("Playground");
  return (
    <ChatProblem retry={onTryAgain === null ? null : { label: t("tryAgain"), onClick: onTryAgain }}>
      <p>{t(`failure.${failureWords(code)}`)}</p>
    </ChatProblem>
  );
}

function Choices({
  options,
  onChoose,
}: {
  options: { id: string; label: string }[];
  onChoose: (label: string) => void;
}) {
  const t = useTranslations("Playground");
  return (
    <div role="group" aria-label={t("choices")} className="flex flex-wrap gap-2">
      {options.map((option) => (
        <Button
          key={option.id}
          type="button"
          variant="outline"
          size="sm"
          className="min-h-11 max-w-full whitespace-normal"
          onClick={() => onChoose(option.label)}
        >
          <span dir="auto" className="wrap-anywhere">
            {option.label}
          </span>
        </Button>
      ))}
    </div>
  );
}

function ReplyBlock({
  turn,
  onChoose,
}: {
  turn: TurnView;
  // Null: the choices are not offered (an older turn, or one is running).
  onChoose: ((label: string) => void) | null;
}) {
  const t = useTranslations("Playground");
  const parts = turn.reply?.parts ?? [];
  const texts = parts.flatMap((part) => (part.type === "text" ? [part.text] : []));
  const options = parts.flatMap((part) => (part.type === "choices" ? part.options : []));
  return (
    <>
      <Bubble who="receptionist">
        {texts.map((text, index) => (
          <Said key={index} text={text} className={index > 0 ? "mt-2" : undefined} />
        ))}
      </Bubble>
      {turn.reply?.outcome === "unknown" && (
        <Badge tone="warning" className="self-start">
          {t("outcomeUnknown")}
        </Badge>
      )}
      <FactsUsed turn={turn} />
      {onChoose !== null && options.length > 0 && <Choices options={options} onChoose={onChoose} />}
    </>
  );
}

// One turn: what the customer wrote, the actions the receptionist took, then her reply, her failure or the
// wait. `last` turns offer the choices and "try again".
export function TurnBlock({
  turn,
  last,
  idle,
  onChoose,
  onTryAgain,
}: {
  turn: TurnView;
  last: boolean;
  idle: boolean;
  onChoose: (label: string) => void;
  onTryAgain: (text: string) => void;
}) {
  const t = useTranslations("Playground");
  return (
    <li className="flex flex-col gap-2">
      <Bubble who="customer">
        <Said text={turn.customer_text} />
      </Bubble>
      {(turn.actions ?? []).map((action, index) => (
        <ActionLine key={index} action={action} />
      ))}
      {turn.state === "replied" && (
        <ReplyBlock turn={turn} onChoose={last && idle ? onChoose : null} />
      )}
      {turn.state === "failed" && (
        <FailureNotice
          code={turn.failure_code}
          onTryAgain={last && idle ? () => onTryAgain(turn.customer_text) : null}
        />
      )}
      {turn.state === "running" && <TypingBubble label={t("waiting")} />}
    </li>
  );
}

// The send that is still on its way: the customer's text, the actions so far and the reply as it grows. The
// growing text is not announced; a screen reader hears the finished reply once (`playground.tsx`).
function PendingBlock({ pending }: { pending: Pending }) {
  const t = useTranslations("Playground");
  return (
    <li className="flex flex-col gap-2" aria-busy="true">
      <Bubble who="customer">
        <Said text={pending.text} />
      </Bubble>
      {pending.actions.map((action, index) => (
        <ActionLine key={index} action={action} />
      ))}
      <Bubble who="receptionist" className={pending.partial === "" ? "text-muted-foreground" : ""}>
        {pending.partial === "" ? t("writing") : <Said text={pending.partial} />}
      </Bubble>
    </li>
  );
}

export function Transcript({
  barId,
  chat,
  live,
  turns,
  pending,
  idle,
  onChoose,
  onTryAgain,
}: {
  // The id of the words in the chat's bar.
  barId: string;
  chat: Chat;
  // The chat's version is the one that is live now.
  live: boolean;
  turns: TurnView[];
  pending: Pending | null;
  idle: boolean;
  onChoose: (label: string) => void;
  onTryAgain: (text: string) => void;
}) {
  const t = useTranslations("Playground");
  // The send that is waiting stands in for the turn it made, which may already be running in the API: the
  // text shown so far stays on screen until the stored reply replaces it, and the turn is not drawn twice.
  const shown = pending === null ? turns : turns.filter((turn) => turn.state !== "running");
  return (
    <section aria-label={t("transcript")} className="flex flex-col">
      <ChatBar>
        {chat.version === null ? (
          <div id={barId} className="min-w-0">
            <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-foreground">
              <span>{t("chatOnDraft")}</span>
              {/* For the eye: the words before it already say it. */}
              <Badge tone="warning" aria-hidden="true">
                {t("versionDraft")}
              </Badge>
            </p>
            <p className="text-small text-muted-foreground">{t("chatOnDraftHelp")}</p>
          </div>
        ) : (
          <div id={barId} className="min-w-0">
            <p className="text-sm font-medium text-foreground">
              {t(live ? "chatOnLive" : "chatOnOld", { version: chat.version })}
            </p>
            {chat.sameAsDraft && (
              <p className="text-small text-muted-foreground">
                {t("draftSame", { version: chat.version })}
              </p>
            )}
          </div>
        )}
      </ChatBar>
      <ol className="flex list-none flex-col gap-3.5 p-4.5">
        <li className="flex flex-col gap-2">
          <Bubble who="receptionist">
            <Said text={chat.greeting} />
          </Bubble>
        </li>
        {shown.map((turn, index) => (
          <TurnBlock
            key={turn.turn}
            turn={turn}
            last={index === shown.length - 1 && pending === null}
            idle={idle}
            onChoose={onChoose}
            onTryAgain={onTryAgain}
          />
        ))}
        {pending !== null && <PendingBlock pending={pending} />}
      </ol>
    </section>
  );
}
