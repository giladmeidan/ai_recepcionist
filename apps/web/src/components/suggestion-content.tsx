import { useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import type { Waiting } from "../api/proposals";
import type { AnyEntry, EntryKey } from "../business/entries";
import { suggestedEntry } from "../business/suggestion-forms";
import { saysTheSame, statusOf } from "../business/suggestions";
import { dayValues } from "../business/details-forms";
import { DayText } from "./day-fields";
import { EntryValue, PlainText, ServiceLine, useEntryName } from "./entry-value";
import { QUOTE_SUMMARY } from "./overview-parts";
import { SourceDetails, SourceName } from "./source-line";
import { StatusPill } from "./status-pill";

// One suggestion in words: what it says, beside what the Brain says now, where it was found, and why it is decided
// alone. Every text in it is from a page, a file or a chat: plain text, never markup or a link.

// What a suggestion is about. An entry that is there keeps its name: an approval does not rename.
export function useSuggestionName() {
  const entryName = useEntryName();
  return (one: Waiting) => entryName(one.kind, (one.before ?? one.suggested) as EntryKey);
}

const TONE = { suggested: "warning", incomplete: "warning", conflict: "danger" } as const;

export function SuggestionPill({ one }: { one: Waiting }) {
  const t = useTranslations("Suggestions.status");
  const status = statusOf(one);
  return <StatusPill tone={TONE[status]}>{t(status)}</StatusPill>;
}

// What it states when that is not a whole entry. A day may say neither open nor closed, only a note.
function Incomplete({ one }: { one: Waiting }) {
  const { kind, suggested } = one;
  if (kind === "hours" && suggested.is_closed == null) {
    return <PlainText>{String(suggested.note ?? "")}</PlainText>;
  }
  return <EntryValue {...({ kind, entry: suggested } as AnyEntry)} />;
}

function Labelled({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="min-w-0">
      <dt className="text-small text-muted-foreground">{label}</dt>
      <dd className={cn("text-sm", className)}>{children}</dd>
    </div>
  );
}

// Of the kinds whose value is a list of fields, only those that an approval changes: the rest would hide them. The
// price and the length of a service are one line, which is always there.
const LISTED: Partial<Record<Waiting["kind"], readonly string[]>> = {
  location: ["city", "street", "phone", "email", "website", "arrival_notes"],
  employee: ["role", "specialties", "notes"],
  service: ["description"],
};

// Before and after, when there is an entry; a new one is only what it would be. `onPage`: the form beside it has the
// whole entry, so all of it is here as it is now, also what the approval does not change.
function Value({ one, edits, onPage }: { one: Waiting; edits: boolean; onPage: boolean }) {
  const t = useTranslations();
  const { kind } = one;
  const now = one.before as Record<string, unknown> | null;
  const then = suggestedEntry(one);
  if (one.after === null && (now === null || kind === "hours")) {
    return (
      <div className="min-w-0 text-sm">
        <Incomplete one={one} />
      </div>
    );
  }
  if (now === null || saysTheSame(one)) {
    return (
      <div className="min-w-0 text-sm">
        <EntryValue {...({ kind, entry: then } as AnyEntry)} />
        {now !== null && (
          <p className="mt-1 text-small text-muted-foreground">
            {t(edits ? "Suggestions.same" : "Suggestions.sameReadOnly")}
          </p>
        )}
      </div>
    );
  }
  const same = (LISTED[kind] ?? []).filter(
    (field) => (now[field] ?? null) === (then[field] ?? null),
  );
  const without = (entry: object, fields: readonly string[] = same) =>
    ({
      kind,
      entry: { ...entry, ...Object.fromEntries(fields.map((field) => [field, null])) },
    }) as AnyEntry;
  const changes = (LISTED[kind] ?? []).filter((field) => !same.includes(field));
  const rest = onPage && same.some((field) => now[field] != null);
  const empty =
    kind !== "service" &&
    LISTED[kind]?.every((field) => same.includes(field) || now[field] == null);
  return (
    <dl className="grid min-w-0 gap-x-6 gap-y-2.5 sm:grid-cols-2">
      <Labelled
        label={t("Suggestions.before")}
        // The design's colour of a value that goes away. Filling what was not known takes nothing away.
        className={cn(
          one.blocks.includes("replaces_value") ? "text-destructive" : "text-muted-foreground",
        )}
      >
        {empty ? t("Details.notFilled") : <EntryValue {...without(now)} />}
      </Labelled>
      <Labelled label={t(one.after ? "Suggestions.after" : "Suggestions.suggested")}>
        <EntryValue {...without(then)} />
      </Labelled>
      {rest && (
        <Labelled label={t("Suggestions.rest")}>
          {kind === "service" ? (
            <PlainText>{String(now.description)}</PlainText>
          ) : (
            <EntryValue {...without(now, changes)} />
          )}
        </Labelled>
      )}
    </dl>
  );
}

// A quote can be a whole page of a file: a long one is folded.
const QUOTE_MAX = 300;

function Found({ one, name }: { one: Waiting; name: string }) {
  const t = useTranslations();
  const folded = one.quote !== null && one.quote.length > QUOTE_MAX;
  return (
    <div className="min-w-0 text-small">
      <p className="wrap-anywhere">
        <SourceName source={one.source} source_name={one.source_name} />
      </p>
      {one.confidence && (
        <p className="flex items-center gap-1.5 text-muted-foreground">
          <span
            aria-hidden="true"
            className={cn(
              "size-2 shrink-0 rounded-full",
              one.confidence === "high" ? "bg-primary" : "bg-warning",
            )}
          />
          {t(`Suggestions.confidence.${one.confidence}`)}
        </p>
      )}
      {folded && (
        <details>
          <summary className={QUOTE_SUMMARY}>
            {t.rich("Sources.quote", {
              name,
              of: (text) => <span className="sr-only">{text}</span>,
            })}
          </summary>
          <SourceDetails found={{ ...one, source_place: null, source_date: null }} />
        </details>
      )}
      <SourceDetails found={folded ? { ...one, quote: null } : one} className="mt-1.5" />
    </div>
  );
}

export function SuggestionContent({
  one,
  name,
  edits,
  differShown = false,
  onPage = false,
}: {
  one: Waiting;
  // As its buttons call it.
  name: string;
  // For who can decide.
  edits: boolean;
  // The suggestions it differs from are beside it, with words of their own.
  differShown?: boolean;
  // On its own page, beside its form.
  onPage?: boolean;
}) {
  const t = useTranslations("Suggestions");
  const reasons = one.blocks.filter((block) => !(differShown && block === "suggestions_differ"));
  return (
    <div className="flex flex-col gap-3">
      <div className={cn("grid gap-x-6 gap-y-3", !differShown && !onPage && "lg:grid-cols-2")}>
        <Value one={one} edits={edits} onPage={onPage} />
        <Found one={one} name={name} />
      </div>
      {one.note !== null && (
        <p className="text-small text-muted-foreground">{t(`notes.${one.note}`)}</p>
      )}
      {reasons.length > 0 && (
        <p className="text-small text-warning">
          {edits && !differShown && !onPage && `${t("alone")} `}
          {reasons.map((block) => t(`blocks.${block}`)).join(" ")}
        </p>
      )}
    </div>
  );
}

// What a value is, in a few words on one line: for the folded line of a suggestion (T213). Text only, so it fits in a
// `<summary>`. The style of the receptionist has no short form.
function Short({
  kind,
  entry,
  fields = [],
}: {
  kind: Waiting["kind"];
  entry: Record<string, unknown>;
  // Of the contact, the fields that were suggested.
  fields?: readonly string[];
}) {
  const text = (...fields: string[]) =>
    fields
      .map((field) => entry[field])
      .filter((value): value is string => typeof value === "string" && value !== "")
      .join(" · ");
  switch (kind) {
    case "service":
      return (
        <ServiceLine
          kind={(entry.price_kind as string | null) ?? null}
          amount={(entry.price_amount as string | null) ?? null}
          minutes={(entry.duration_minutes as number | null) ?? null}
        />
      );
    case "hours":
      return entry.is_closed == null ? (
        <bdi>{text("note")}</bdi>
      ) : (
        <DayText values={dayValues(entry as Parameters<typeof dayValues>[0])} />
      );
    case "policy":
      return <bdi>{text("statement")}</bdi>;
    case "faq":
      return <bdi>{text("answer")}</bdi>;
    case "employee":
      return <bdi>{text("role", "specialties")}</bdi>;
    case "location":
      return <bdi>{text(...fields)}</bdi>;
    default:
      return null;
  }
}

// The kinds whose value fits on a line, so before and after can stand side by side.
const BESIDE: readonly Waiting["kind"][] = ["service", "hours", "policy", "faq"];

// The folded line of a suggestion: what it would make, after what it says now when it changes a value, and where it
// was found. The arrow points the way the line is read.
export function SuggestionLine({ one }: { one: Waiting }) {
  const t = useTranslations("Suggestions");
  const now = one.before as Record<string, unknown> | null;
  const changes =
    now !== null && one.after !== null && !saysTheSame(one) && BESIDE.includes(one.kind);
  return (
    <>
      {changes && (
        <>
          <span className="text-muted-foreground line-through">
            <Short kind={one.kind} entry={now} />
          </span>
          <span
            aria-hidden="true"
            className="mx-1.5 inline-block text-subtle-foreground rtl:-scale-x-100"
          >
            →
          </span>
          <span className="sr-only">{t("after")}: </span>
        </>
      )}
      <span className="text-primary">
        <Short
          kind={one.kind}
          entry={suggestedEntry(one)}
          fields={(LISTED.location ?? []).filter((field) => field in one.suggested)}
        />
      </span>
      <span className="text-small text-muted-foreground">
        {" · "}
        <SourceName source={one.source} source_name={one.source_name} />
      </span>
    </>
  );
}
