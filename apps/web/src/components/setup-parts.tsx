"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { Badge, Button, buttonVariants, Card, cn } from "@aibos/ui";
import type { AnyEntry } from "../business/entries";
import { SECTION_OF } from "../business/entries";
import {
  changesOf,
  groupTone,
  isSettings,
  isStep,
  missingInOrder,
  STEPS,
  type ChangeEcho,
  type OnboardingSession,
  type OnboardingState,
  type OnboardingStatus,
  type RecordedNone,
} from "../setup/view";
import { recordedCount, type InterviewTurn, type Recorded } from "../setup/state";
import {
  AgentBubble as ChatAgentBubble,
  OwnerBubble as ChatOwnerBubble,
  OWNER_SIDE,
} from "./chat-parts";
import { EntryValue, useEntryName } from "./entry-value";

// The pieces of the setup screen (T203), in the design's pattern (Setup.dc.html) and the design system's look (T219):
// the stepper, the agent's and the owner's bubbles (the one chat look, `chat-parts.tsx`), what an answer recorded under
// it, and the Brain's panel beside the chat. Everything the owner or
// the model wrote is TEXT (never markup), with `dir="auto"`. What was recorded is read from the turn's rows, never
// from the model's words (decision 3).
const TEXT = "whitespace-pre-line wrap-anywhere";

// The catalog's words of a requirement (`Catalog.<group>.<name>.{label,hint,why}`), or null for an id this page does
// not know (a newer API): never the raw id.
export function useCatalog() {
  const t = useTranslations("Catalog");
  return (id: string, part: "label" | "hint" | "why"): string | null => {
    const key = `${id}.${part}` as Parameters<typeof t>[0];
    return /^[a-z][a-z_]*\.[a-z][a-z_]*$/.test(id) && t.has(key) ? t(key) : null;
  };
}

const CHECK = (
  <svg
    aria-hidden="true"
    width="12"
    height="12"
    viewBox="0 0 16 16"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
    className="fill-none stroke-brand-foreground"
  >
    <path d="M3 8.5l3 3 7-7" />
  </svg>
);

// The plan's four steps (D4: not the design's nine; T223: sources first, the settings on their own screen), the current one marked. Done ones are cobalt with a check, the
// current one navy with a ring and its name in the heavier weight, the upcoming ones muted with their number: never
// told by colour alone. The line
// between two steps is drawn only where the four fit in one row (the list's own width, a container query): a narrow
// window wraps the steps with no line left hanging at the end of a row.
export function Stepper({ state }: { state: OnboardingState }) {
  const t = useTranslations("Setup");
  const at = isStep(state) ? STEPS.indexOf(state) : -1;
  return (
    <div className="@container rounded-xl border bg-card px-4.5 py-3.5 shadow-xs">
      <ol
        aria-label={t("stepsLabel")}
        className="flex list-none flex-wrap items-center gap-x-4 gap-y-2.5 @2xl:flex-nowrap @2xl:gap-x-2"
      >
        {STEPS.map((step, index) => {
          const done = index < at;
          const current = index === at;
          return (
            <li
              key={step}
              aria-current={current ? "step" : undefined}
              className="flex min-w-0 items-center gap-2 @2xl:flex-1 @2xl:basis-auto"
            >
              <span
                className={cn(
                  "flex items-center gap-2 text-small whitespace-nowrap",
                  current ? "font-medium text-foreground" : "text-muted-foreground",
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "flex size-5.5 shrink-0 items-center justify-center rounded-full text-caption",
                    done && "bg-brand",
                    current && "border-2 border-primary font-semibold text-primary",
                    !done && !current && "border",
                  )}
                >
                  {done ? CHECK : index + 1}
                </span>
                {t(`steps.${step}`)}
              </span>
              {index < STEPS.length - 1 && (
                <span
                  aria-hidden="true"
                  data-connector=""
                  className={cn(
                    "hidden h-px min-w-3 flex-1 @2xl:block",
                    done ? "bg-brand" : "bg-border",
                  )}
                />
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function AgentBubble({ children }: { children: React.ReactNode }) {
  const t = useTranslations("Setup");
  return <ChatAgentBubble name={t("agent")}>{children}</ChatAgentBubble>;
}

// The thinking bubble's lines (T224). A stage that is going on has a spinner (still under prefers-reduced-motion); one
// that is over has a tick. The words say it all, so both marks are for the eye only.
function StageMark({ over }: { over: boolean }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={over ? "size-4 shrink-0 text-brand" : "size-4 shrink-0 motion-safe:animate-spin"}
    >
      {over ? (
        <path d="M3 8.5l3.2 3.2L13 5" />
      ) : (
        <>
          <circle cx="8" cy="8" r="6" className="opacity-25" />
          <path d="M14 8a6 6 0 0 0-6-6" />
        </>
      )}
    </svg>
  );
}

function StageLine({ over, children }: { over: boolean; children: React.ReactNode }) {
  return (
    <li className={cn("flex items-center gap-2", over ? "text-muted-foreground" : "")}>
      <StageMark over={over} />
      <span>{children}</span>
    </li>
  );
}

// A turn this page sent: reading the answer, until the API says it recorded it; then what it recorded, and the next
// question being prepared, until the question's first words come (and the bubble shows them instead).
export function ThinkingStages({ recorded }: { recorded: Recorded | null }) {
  const t = useTranslations("Setup.chapters.stage");
  if (recorded === null) {
    return (
      <ul className="flex flex-col gap-1">
        <StageLine over={false}>{t("reading")}</StageLine>
      </ul>
    );
  }
  const count = recordedCount(recorded);
  return (
    <ul className="flex flex-col gap-1">
      <StageLine over>{count > 0 ? t("recorded", { count }) : t("nothing")}</StageLine>
      <StageLine over={false}>{t("preparing")}</StageLine>
    </ul>
  );
}

// A turn running that this page did not send (a reload in the middle, another tab): the stage is not known.
export function WorkingLine() {
  const t = useTranslations("Setup.chapters.stage");
  return (
    <ul className="flex flex-col gap-1">
      <StageLine over={false}>{t("working")}</StageLine>
    </ul>
  );
}

export function OwnerBubble({ text }: { text: string }) {
  const t = useTranslations("Setup");
  return (
    <ChatOwnerBubble who={t("you")}>
      <p dir="auto" className={TEXT}>
        {text}
      </p>
    </ChatOwnerBubble>
  );
}

// The agent's question from the catalog (its hint), with "why we ask" under it (SA-2).
export function CatalogQuestion({ requirement }: { requirement: string }) {
  const catalog = useCatalog();
  return (
    <>
      <p className={TEXT}>{catalog(requirement, "hint")}</p>
      <Why requirement={requirement} />
    </>
  );
}

export function Why({ requirement }: { requirement: string | null | undefined }) {
  const t = useTranslations("Setup");
  const catalog = useCatalog();
  const why = requirement ? catalog(requirement, "why") : null;
  if (why === null) return null;
  return <p className="mt-1.5 text-small text-muted-foreground">{t("why", { why })}</p>;
}

// What a none is about: its field's words, else its section's.
const NONE_FIELD: Record<string, string> = {
  city: "DetailsForm.contact.city",
  street: "DetailsForm.contact.street",
  phone: "DetailsForm.contact.phone",
  email: "DetailsForm.contact.email",
  website: "DetailsForm.contact.website",
  arrival_notes: "DetailsForm.contact.arrivalNotes",
  description: "Playground.facts.fields.description",
  duration_minutes: "Playground.facts.fields.duration_minutes",
  role: "DetailsForm.staff.role",
  specialties: "DetailsForm.staff.specialties",
  notes: "DetailsForm.staff.notes",
  greeting: "DetailsForm.preferences.greeting",
  tone: "DetailsForm.preferences.tone",
  handoff_rules: "DetailsForm.preferences.handoffRules",
  topics_to_avoid: "DetailsForm.preferences.topicsToAvoid",
};

function useNoneName() {
  const t = useTranslations();
  return (none: RecordedNone): string => {
    const key = none.field ? NONE_FIELD[none.field] : undefined;
    if (key !== undefined) return t(key as Parameters<typeof t>[0]);
    return none.kind ? t(`Details.sections.${SECTION_OF[none.kind]}.title`) : "";
  };
}

function Quote({ text }: { text: string }) {
  const t = useTranslations("Setup.echo");
  return (
    <p className="text-small text-muted-foreground">
      {t("quote")}:{" "}
      <q dir="auto" className="text-foreground wrap-anywhere">
        {text}
      </q>
    </p>
  );
}

export type UndoSlot = (target: {
  kind: "change" | "none";
  id: string;
  name: string;
}) => React.ReactNode;

// What one change is about, for its undo's name (the fact, not only the section): a one-row section by the fields it
// holds ("עיר חולון"; the preferences by their names only, their texts are long), any other entry by its name.
const LOCATION_FIELDS = ["city", "street", "phone", "email", "website", "arrival_notes"] as const;
const LOCATION_LABEL = {
  city: "contact.city",
  street: "contact.street",
  phone: "contact.phone",
  email: "contact.email",
  website: "contact.website",
  arrival_notes: "contact.arrivalNotes",
} as const;
const PREFERENCE_LABEL = {
  greeting: "preferences.greeting",
  tone: "preferences.tone",
  reply_length: "preferences.replyLength",
  topics_to_avoid: "preferences.topicsToAvoid",
  handoff_rules: "preferences.handoffRules",
} as const;

function useFactName() {
  const form = useTranslations("DetailsForm");
  const details = useTranslations("Details");
  const entryName = useEntryName();
  return (change: ChangeEcho): string => {
    const text = (value: unknown) => (typeof value === "string" ? value.trim() : "");
    const parts = change.entries.flatMap((entry): string[] => {
      switch (change.kind) {
        case "location":
          return LOCATION_FIELDS.flatMap((field) =>
            text(entry[field]) ? [`${form(LOCATION_LABEL[field])} ${text(entry[field])}`] : [],
          );
        case "preferences":
          return Object.entries(PREFERENCE_LABEL).flatMap(([field, key]) =>
            text(entry[field]) ? [form(key)] : [],
          );
        default:
          return [entryName(change.kind, entry as never)].filter(Boolean);
      }
    });
    return parts.join(", ") || details(`sections.${SECTION_OF[change.kind]}.title`);
  };
}

// "בוטל" takes the focus after an undo (the button it replaces is gone): `data-undone` finds it.
function Undone({ id }: { id: string }) {
  const t = useTranslations("Setup.echo");
  return (
    <span data-undone={id} tabIndex={-1} className="text-small text-muted-foreground">
      {t("undone")}
    </span>
  );
}

function ChangeItem({ change, undo }: { change: ChangeEcho; undo: UndoSlot }) {
  const entryName = useEntryName();
  const details = useTranslations("Details");
  const factName = useFactName();
  const names = change.entries.map((entry) => entryName(change.kind, entry as never));
  const name =
    names.filter(Boolean).join(", ") || details(`sections.${SECTION_OF[change.kind]}.title`);
  return (
    <li className="flex flex-col gap-1.5 rounded-lg bg-background px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="font-medium">
          <bdi>{name}</bdi>
        </p>
        {change.undone ? (
          <Undone id={change.changeId} />
        ) : (
          undo({ kind: "change", id: change.changeId, name: factName(change) })
        )}
      </div>
      {!change.undone && (
        <div className="flex flex-col gap-1 text-small">
          {change.entries.map((entry, index) => (
            <EntryValue key={index} {...({ kind: change.kind, entry } as AnyEntry)} />
          ))}
        </div>
      )}
      {change.quotes.map((quote) => (
        <Quote key={quote} text={quote} />
      ))}
    </li>
  );
}

// An undone none is deleted, so after a reload its row names nothing (no kind, field or quote): the line then says only
// that there was a "none", never an empty label.
function NoneItem({ none, undo }: { none: RecordedNone; undo: UndoSlot }) {
  const t = useTranslations("Setup.echo");
  const name = useNoneName()(none);
  return (
    <li className="flex flex-col gap-1.5 rounded-lg bg-background px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p>{name ? t("none", { what: name }) : t("noneGone")}</p>
        {none.undone ? <Undone id={none.id} /> : undo({ kind: "none", id: none.id, name })}
      </div>
      {none.quote && <Quote text={none.quote} />}
    </li>
  );
}

// What one answer recorded, under the owner's bubble: each change and each none with its own undo, how many wait in
// "מוח עסקי" (a count and a link, D3), and how many were not recorded (a count, never their text).
export function Echo({
  turn,
  undo,
  suggestionsHref,
}: {
  turn: InterviewTurn;
  undo: UndoSlot;
  suggestionsHref: string;
}) {
  const t = useTranslations("Setup.echo");
  const changes = changesOf(turn);
  if (
    changes.length === 0 &&
    turn.nones.length === 0 &&
    turn.suggestions === 0 &&
    turn.refused === 0
  ) {
    return null;
  }
  return (
    <section
      aria-label={t("title")}
      className={cn("flex w-full flex-col gap-2 rounded-xl border bg-card px-3 py-2.5", OWNER_SIDE)}
    >
      {(changes.length > 0 || turn.nones.length > 0) && (
        <>
          <h3 className="text-caption font-medium text-brand">{t("title")}</h3>
          <ul className="flex list-none flex-col gap-1.5 p-0">
            {changes.map((change) => (
              <ChangeItem key={change.changeId} change={change} undo={undo} />
            ))}
            {turn.nones.map((none) => (
              <NoneItem key={none.id} none={none} undo={undo} />
            ))}
          </ul>
        </>
      )}
      {turn.suggestions > 0 && (
        <p className="text-small text-warning">
          {t("suggestions", { count: turn.suggestions })}{" "}
          <a
            href={suggestionsHref}
            className="font-medium text-brand underline underline-offset-4 hover:text-brand-hover"
          >
            {t("suggestionsLink")}
          </a>
        </p>
      )}
      {turn.refused > 0 && (
        <p className="text-small text-muted-foreground">{t("refused", { count: turn.refused })}</p>
      )}
    </section>
  );
}

// A group's bar: cobalt when the group is complete, amber otherwise (the count beside it says the same in numbers).
export const BAR_TONE = { done: "bg-brand", partial: "bg-warning", empty: "bg-warning" } as const;
// How many missing items the panel lists before "and N more", which opens the whole list.
const MISSING_SHOWN = 8;

// The Brain beside the chat: the readiness percent (no threshold, owner decision 4), per group, and "עדיין חסר" with
// "why we ask": the critical ones first, each marked in the danger colour and in words, then the useful ones. A
// waiting one links to "מוח עסקי" (decision 6); a skipped one says it comes last.
export function ReadinessPanel({
  readiness,
  session,
  suggestionsHref,
}: {
  readiness: OnboardingStatus;
  session: OnboardingSession;
  suggestionsHref: string;
}) {
  const t = useTranslations("Setup.panel");
  const groups = useTranslations("Catalog.groups");
  const catalog = useCatalog();
  const [all, setAll] = useState(false);
  const listId = useId();
  const missing = missingInOrder(
    readiness.missing.filter((item) => catalog(item.id, "label") !== null),
  );
  const shown = all ? missing : missing.slice(0, MISSING_SHOWN);
  return (
    <div className="flex flex-col gap-4">
      <Card className="flex flex-col gap-1">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-h3">{t("title")}</h2>
          <span className="text-caption text-muted-foreground">{t("live")}</span>
        </div>
        <p className="flex items-baseline gap-2">
          <bdi dir="ltr" className="text-h1 tabular-nums">
            {readiness.percent}%
          </bdi>
          <span className="text-small text-muted-foreground">{t("readiness")}</span>
        </p>
        <ul aria-label={t("groupsLabel")} className="flex list-none flex-col p-0">
          {readiness.groups.map((group) => {
            const tone = groupTone(group.done, group.total);
            const width = group.total === 0 ? 0 : Math.round((group.done / group.total) * 100);
            return (
              <li key={group.group} className="flex flex-col gap-1.5 border-t py-2.5">
                <div className="flex justify-between gap-2 text-sm">
                  <span>
                    {groups.has(group.group as never) ? groups(group.group as never) : ""}
                  </span>
                  <bdi dir="ltr" className="text-caption text-muted-foreground tabular-nums">
                    {group.done}/{group.total}
                  </bdi>
                </div>
                <div aria-hidden="true" className="h-1.5 rounded-sm bg-muted">
                  <div
                    data-tone={tone}
                    className={cn("h-1.5 rounded-sm", BAR_TONE[tone])}
                    style={{ width: `${width}%` }}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      </Card>
      <Card className="flex flex-col gap-3">
        <h2 className="text-h3">{t("missing")}</h2>
        {missing.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("nothingMissing")}</p>
        ) : (
          <ul id={listId} className="flex list-none flex-col gap-2 p-0">
            {shown.map((item) => {
              const label = catalog(item.id, "label")!;
              const why = catalog(item.id, "why");
              return (
                <li
                  key={item.id}
                  className="flex flex-col gap-1 border-t pt-2 first:border-t-0 first:pt-0"
                >
                  <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                    {label}
                    {item.tier === "critical" && <Badge tone="danger">{t("critical")}</Badge>}
                    {item.status === "waiting" && (
                      <a
                        href={suggestionsHref}
                        className="inline-flex min-h-11 items-center text-caption text-brand underline underline-offset-4 hover:text-brand-hover sm:min-h-0"
                      >
                        {t("waiting")}
                      </a>
                    )}
                    {item.status === "missing" && session.skipped.includes(item.id) && (
                      <span className="text-caption text-muted-foreground">{t("later")}</span>
                    )}
                  </span>
                  {why !== null && (
                    <details className="text-small text-muted-foreground">
                      <summary className="min-h-11 cursor-pointer py-3 sm:min-h-0 sm:py-1">
                        <span aria-hidden="true">{t("whyLabel")}</span>
                        <span className="sr-only">{t("whyAbout", { label })}</span>
                      </summary>
                      <p className="pt-1">{why}</p>
                    </details>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {missing.length > MISSING_SHOWN && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={all}
            aria-controls={listId}
            className="min-h-11 self-start sm:min-h-8"
            onClick={() => setAll(!all)}
          >
            {all ? t("less") : t("more", { count: missing.length - MISSING_SHOWN })}
          </Button>
        )}
      </Card>
    </div>
  );
}

// "מה עוד חסר" on the READY step (spec 3.7): the critical items first, each with where it is put right. One the agent
// asks goes back to the interview (a button, for who writes); one waiting for approval goes to "מוח עסקי"; one of the
// receptionist's settings goes to its card on that screen. Folds after the panel's count, as the panel's list does.
export function ReadyMissing({
  readiness,
  suggestionsHref,
  settingsHref,
  onComplete,
  busy,
}: {
  readiness: OnboardingStatus;
  suggestionsHref: string;
  settingsHref: (requirement: string) => string;
  // Null: a reader, who cannot move the setup.
  onComplete: (() => void) | null;
  busy: boolean;
}) {
  const t = useTranslations("Setup.panel");
  const ready = useTranslations("Setup.readyStep");
  // T227's own name for the settings screen's main way to fill them, so both screens say the same words.
  const describe = useTranslations("Receptionist.suggest.describe");
  const publish = useTranslations("Publish.warning");
  const catalog = useCatalog();
  const [all, setAll] = useState(false);
  const listId = useId();
  const missing = missingInOrder(
    readiness.missing.filter((item) => catalog(item.id, "label") !== null),
  );
  if (missing.length === 0) {
    return <p className="text-muted-foreground">{ready("nothingMissing")}</p>;
  }
  const shown = all ? missing : missing.slice(0, MISSING_SHOWN);
  const LINK =
    "inline-flex min-h-11 items-center font-medium text-brand underline underline-offset-4 hover:text-brand-hover sm:min-h-0";
  return (
    <>
      <ul id={listId} className="flex list-none flex-col gap-2 p-0">
        {shown.map((item) => (
          <li
            key={item.id}
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t pt-2 first:border-t-0 first:pt-0"
          >
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              {catalog(item.id, "label")}
              {item.tier === "critical" && <Badge tone="danger">{t("critical")}</Badge>}
            </span>
            {isSettings(item.id) ? (
              <a href={settingsHref(item.id)} className={LINK}>
                {ready("toSettings", { describe: describe("label") })}
              </a>
            ) : item.status === "waiting" ? (
              <a href={suggestionsHref} className={LINK}>
                {t("waiting")}
              </a>
            ) : (
              onComplete !== null && (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  className="min-h-11 sm:min-h-8"
                  disabled={busy}
                  aria-label={ready("completeItem", { item: catalog(item.id, "label") ?? "" })}
                  onClick={onComplete}
                >
                  {publish("toSetup")}
                </Button>
              )
            )}
          </li>
        ))}
      </ul>
      {missing.length > MISSING_SHOWN && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-expanded={all}
          aria-controls={listId}
          className="min-h-11 self-start sm:min-h-8"
          onClick={() => setAll(!all)}
        >
          {all ? t("less") : t("more", { count: missing.length - MISSING_SHOWN })}
        </Button>
      )}
    </>
  );
}

// A link that looks like a quiet button.
export const linkButton = (variant: "secondary" | "outline" | "default" = "secondary") =>
  buttonVariants({ variant });
