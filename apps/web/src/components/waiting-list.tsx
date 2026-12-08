"use client";

import { Fragment, useActionState, useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, type AlertTone, buttonVariants, Checkbox, cn, EmptyState } from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import { APPROVED_COOKIE } from "../business/saved-cookie";
import { decideAction, type DecisionState } from "../business/suggestion-actions";
import { BULK_MAX, CONFLICTS, type Group } from "../business/suggestions";
import { ConflictCard, type CardBrain, type CardRow } from "./conflict-card";
import { StatusPill } from "./status-pill";
import { SubmitButton } from "./submit-button";

// Choosing and deciding what was suggested. One decision runs at a time, so two clicks are one action: every button
// waits for the answer, which comes with the page drawn again. What came of it is a message that gets the focus (no
// live region, as in `undo.tsx`), at the suggestion it was about, or where that was. Whatever holds the message is
// drawn open, so the focus can reach it (T213: the groups and the suggestions in them fold).

// One line: a fact, and every suggestion that states it (T209). `pill`, `content` and what the card shows of it are
// made on the server (`waiting-suggestions.tsx`).
type Row = CardRow & {
  // It may be approved with others: only these can be chosen.
  bulk: boolean;
  // Its name as text, and drawn with only the entry's name in a direction of its own (`title` is the text).
  shown: React.ReactNode;
  pill: React.ReactNode;
  // What it would make and where it was found, on the line that opens it.
  line: React.ReactNode;
  content: React.ReactNode;
  // Of what kind it is, and the entries and suggestions its name is near: asked about, never assumed.
  kind: string;
  similar: { type: "entry" | "suggestion"; id: string; name: string }[];
};
// A card (T209): the Brain's value among its options when it is about an entry, and whether a value may be missing.
type Card = { brain: CardBrain | null; partial: boolean };
// `name` is what the suggestions are about, and `card` is set for those that are one card.
type Set_ = { name: string; card: Card | null; rows: Row[] };
export type GroupRows = {
  group: Group | typeof CONFLICTS;
  title: string;
  count: string;
  critical: boolean;
  sets: Set_[];
};

// What opens for the keyboard beside the box that was ticked last: from there the bar can be a whole list away.
const TO_CHOSEN =
  "sr-only focus-visible:not-sr-only focus-visible:absolute focus-visible:start-5 focus-visible:top-full focus-visible:z-dropdown focus-visible:h-11 focus-visible:bg-background focus-visible:px-4.5";

// The decision that says a near name is the same one.
const LINK = "link";

const START: DecisionState = { status: "idle" };
const decide = orUnavailable<DecisionState>(decideAction, (formData) =>
  formData.get("decision") === "many"
    ? { status: "manyKept", problem: "unavailable" }
    : {
        status: "kept",
        problem: "unavailable",
        id: String(formData.get("proposal")),
        group: String(formData.get("group")),
        previous: String(formData.get("previous")),
      },
);

const rowsOf = ({ sets }: GroupRows) => sets.flatMap((set) => set.rows);
// Stands where a name goes in a message, so that only the name is drawn in a direction of its own.
const MARK = "\u2063";

// The tone of what came of a decision: a success (the kit's check mark) only when everything asked went through; some
// or none of many approved is a warning; one that was already handled, or a rejection, is news; a refusal is danger.
export function toneOf(state: Exclude<DecisionState, { status: "idle" }>): AlertTone {
  switch (state.status) {
    case "kept":
    case "manyKept":
      return "danger";
    case "approved":
    case "settled":
      return "success";
    case "many":
      return state.approved > 0 && state.notApproved.length === 0 ? "success" : "warning";
    case "decided":
    case "rejected":
    case "brainKept":
    case "linkedEntry":
    case "linkedSuggestion":
      return "info";
  }
}

function Message({
  state,
  titles,
}: {
  state: DecisionState;
  titles: Map<string, React.ReactNode>;
}) {
  const t = useTranslations("Suggestions");
  const c = useTranslations("Conflicts");
  const message = useRef<HTMLDivElement>(null);
  useEffect(() => message.current?.focus(), [state]);
  if (state.status === "idle") return null;
  const refused = state.status === "kept" || state.status === "manyKept";
  // What stayed in the list, by name. One that was decided elsewhere is not there any more.
  const stayed = state.status === "many" ? state.notApproved : [];
  const named = stayed.filter(({ id }) => titles.has(id));
  // The kit's alert in the tone of the answer (`toneOf`). It is said by getting the focus, so it has no role of its own.
  return (
    <Alert ref={message} tabIndex={-1} tone={toneOf(state)} className="scroll-mt-24">
      {refused ? (
        <p>{t(`problems.${state.problem}`)}</p>
      ) : state.status !== "many" ? (
        <p>
          {state.status === "settled" ||
          state.status === "brainKept" ||
          state.status === "linkedEntry" ||
          state.status === "linkedSuggestion"
            ? c(state.status)
            : t(state.status)}
        </p>
      ) : (
        <>
          <p>{t("approvedMany", { count: state.approved })}</p>
          {named.length > 0 && (
            <>
              <p className="mt-2">{t("stayed")}</p>
              <ul className="list-disc ps-5">
                {named.map(({ id, reason }) => (
                  <li key={id} className="wrap-anywhere">
                    {t.rich("stayedLine", {
                      name: () => titles.get(id),
                      reason: t(`reasons.${reason}`),
                    })}
                  </li>
                ))}
              </ul>
            </>
          )}
          {stayed.length > named.length && (
            <p className="mt-2">{t("decidedMany", { count: stayed.length - named.length })}</p>
          )}
        </>
      )}
    </Alert>
  );
}

// The hidden fields of every decision.
function Target({ businessId }: { businessId: string }) {
  return (
    <>
      <input type="hidden" name="locale" value={useLocale()} />
      <input type="hidden" name="business" value={businessId} />
    </>
  );
}

// The open and closed mark of what folds. It turns with the `<details>` it is in.
function Chevron({ className }: { className: string }) {
  return (
    <svg
      aria-hidden="true"
      width="16"
      height="16"
      viewBox="0 0 16 16"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cn("shrink-0 fill-none stroke-current text-muted-foreground", className)}
    >
      <path d="M4 6l4 4 4-4" />
    </svg>
  );
}

// The icon of an empty list: nothing waits, everything was decided. Decorative.
const CHECKS = (
  <svg
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M4 7.5l2 2 3.5-3.5M4 15.5l2 2 3.5-3.5M13 8h7M13 16h7" />
  </svg>
);

// What opens a `<details>` here: a row of 44 px at least, with no marker of the platform's own.
const SUMMARY =
  "flex min-h-11 cursor-pointer list-none items-center [&::-webkit-details-marker]:hidden";

export function WaitingList({
  businessId,
  edits,
  approved,
  count,
  intro,
  more,
  groups,
}: {
  businessId: string;
  edits: boolean;
  approved: boolean;
  // How many wait, in words; null for none.
  count: string | null;
  intro: string;
  more: string | null;
  groups: GroupRows[];
}) {
  const t = useTranslations("Suggestions");
  const c = useTranslations("Conflicts");
  const [answer, action, pending] = useActionState(decide, START);
  const heading = useId();

  // An approval on a suggestion's own page ended here: the cookie that says so is deleted, so it is said once.
  const [arrived] = useState<DecisionState>(
    approved ? { status: "approved", id: "", group: "", previous: "" } : START,
  );
  useEffect(() => {
    if (arrived.status !== "idle") {
      document.cookie = `${APPROVED_COOKIE}=; Max-Age=0; Path=${window.location.pathname}`;
    }
  }, [arrived]);

  // Only what may go in bulk can be chosen, and what is gone or may not go any more is not chosen either.
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const rows = groups.flatMap(rowsOf);
  const open = rows.filter((row) => row.bulk).map((row) => row.id);
  const chosen = open.filter((id) => picked.has(id));
  // Bulk does not expand duplicates: a line goes with every one of its ids, and one call takes at most BULK_MAX.
  const sizeOf = (id: string) => rows.find((row) => row.id === id)?.ids.length ?? 1;
  const used = chosen.reduce((sum, id) => sum + sizeOf(id), 0);
  const full = used >= BULK_MAX;
  const [last, setLast] = useState("");
  const bar = useRef<HTMLButtonElement>(null);
  // All of `ids` that still fit, or none of them when nothing can be added. `box` is the one that was clicked.
  const toggle = (box: string, ids: string[]) => {
    setLast(box);
    let room = BULK_MAX - used;
    const add = ids.filter((id) => {
      if (picked.has(id) || sizeOf(id) > room) return false;
      room -= sizeOf(id);
      return true;
    });
    const keep = add.length > 0 ? chosen : chosen.filter((id) => !ids.includes(id));
    setPicked(new Set([...keep, ...add]));
  };

  const toChosen = (box: string) =>
    chosen.length > 0 &&
    last === box && (
      <button
        type="button"
        onClick={() => bar.current?.focus()}
        className={cn(buttonVariants({ variant: "secondary" }), TO_CHOSEN)}
      >
        {t("toChosen")}
      </button>
    );

  // Where the message is: in its suggestion while that is still listed, else after the one that was before it, and
  // above the list when the whole group went or it is about many.
  const state = answer.status === "idle" ? arrived : answer;
  const titles = new Map(rows.flatMap((row) => row.ids.map((id) => [id, row.shown] as const)));
  const message = state.status !== "idle" && <Message state={state} titles={titles} />;
  const about = "id" in state ? state : null;
  const inRow = about !== null && titles.has(about.id);
  const group = about && !inRow ? groups.find((one) => one.group === about.group) : undefined;
  const afterSet =
    group?.sets.findIndex((set) => set.rows.some((row) => row.id === about?.previous)) ?? -1;
  const holds = (one: GroupRows) =>
    group === one || (inRow && rowsOf(one).some((row) => row.id === about?.id));

  // A near name is asked about, never assumed (T209): "is it the same one?", one answer for each entry or suggestion it
  // is near. Yes links them (nothing is approved: the two are compared next); no is approving it as a detail of its
  // own, or rejecting it, with the other buttons.
  const near = (one: Row, inGroup: string, previous: string) => {
    const kind = one.kind === "employee" ? "employee" : one.kind === "service" ? "service" : null;
    if (!edits || kind === null || one.similar.length === 0) return null;
    const around = (key: "similarEntry" | "similarSuggestion", name: string) => {
      const [before = "", after = ""] = c(key, { name: MARK }).split(MARK);
      return (
        <>
          {before}
          <bdi>{name}</bdi>
          {after}
        </>
      );
    };
    return (
      <div className="flex flex-col gap-2 rounded-lg bg-muted p-3">
        <p className="text-sm font-medium">{c(`${kind}.similar`)}</p>
        <p className="text-small text-muted-foreground">{c("similarHint")}</p>
        {one.similar.map(({ type, id, name }) => (
          <form
            key={id}
            action={action}
            className="flex flex-wrap items-center gap-x-3 gap-y-1 max-sm:*:px-2.5"
          >
            <Target businessId={businessId} />
            <input type="hidden" name="proposal" value={one.id} />
            <input type="hidden" name="group" value={inGroup} />
            <input type="hidden" name="previous" value={previous} />
            <input type="hidden" name="decision" value={LINK} />
            {one.ids.slice(1).map((other) => (
              <input key={other} type="hidden" name="also" value={other} />
            ))}
            {type === "entry" ? (
              <input type="hidden" name="entry" value={id} />
            ) : (
              <input type="hidden" name="suggestion" value={id} />
            )}
            <span className="min-w-0 flex-1 text-sm wrap-anywhere">
              {around(type === "entry" ? "similarEntry" : "similarSuggestion", name)}
            </span>
            <SubmitButton
              variant="secondary"
              disabled={pending}
              label={c(`${kind}.same`)}
              pendingLabel={t("approving")}
              accessibleName={c(`${kind}.sameOf`, { name })}
            />
          </form>
        ))}
      </div>
    );
  };

  // The buttons of one suggestion, and what came of deciding it. The duplicates of a line are decided with it.
  const decision = (one: Row, inGroup: GroupRows, boxed: boolean) => {
    const rows = rowsOf(inGroup);
    const previous = rows[rows.indexOf(one) - 1]?.id ?? "";
    const asked = one.similar.length > 0 && (one.kind === "service" || one.kind === "employee");
    return (
      <>
        {inRow && about?.id === one.id && message}
        {near(one, inGroup.group, previous)}
        {edits && (
          <form
            action={action}
            className={cn(
              "flex flex-wrap items-center gap-2 max-sm:*:px-2.5",
              boxed && "mt-auto pt-1",
            )}
          >
            <Target businessId={businessId} />
            <input type="hidden" name="proposal" value={one.id} />
            {one.ids.slice(1).map((id) => (
              <input key={id} type="hidden" name="also" value={id} />
            ))}
            <input type="hidden" name="seen" value={one.seen} />
            <input type="hidden" name="group" value={inGroup.group} />
            <input type="hidden" name="previous" value={previous} />
            {one.whole && (
              <SubmitButton
                name="decision"
                value="approve"
                variant="secondary"
                disabled={pending}
                label={asked ? c(`${one.kind as "service" | "employee"}.separate`) : t("approve")}
                pendingLabel={t("approving")}
                accessibleName={
                  asked
                    ? c(`${one.kind as "service" | "employee"}.separateOf`, { name: one.title })
                    : t("approveOf", { name: one.title })
                }
              />
            )}
            <a
              href={one.href}
              aria-label={t(one.whole ? "editOf" : "completeOf", { name: one.title })}
              className={buttonVariants({ variant: "secondary" })}
            >
              {t(one.whole ? "edit" : "complete")}
            </a>
            <SubmitButton
              name="decision"
              value="reject"
              variant="ghost"
              disabled={pending}
              label={t("reject")}
              pendingLabel={t("rejecting")}
              accessibleName={t("rejectOf", { name: one.title })}
            />
          </form>
        )}
      </>
    );
  };

  const box = (one: Row) =>
    edits && (
      <>
        {one.bulk ? (
          <Checkbox
            aria-label={t("select", { name: one.title })}
            checked={picked.has(one.id)}
            disabled={full && !picked.has(one.id)}
            onChange={() => toggle(one.id, [one.id])}
            className="shrink-0"
          />
        ) : (
          <span aria-hidden="true" className="size-11 shrink-0" />
        )}
        {toChosen(one.id)}
      </>
    );

  // One suggestion on its own: a line that opens to all of it.
  const line = (one: Row, inGroup: GroupRows) => (
    <li
      key={one.id}
      className="relative flex items-start gap-x-1 border-t ps-1.5 pe-5 transition-[background-color] last:rounded-b-xl has-[>details[open]]:bg-background"
    >
      {box(one)}
      <details
        open={inRow && about?.id === one.id ? true : undefined}
        className="group/row min-w-0 flex-1"
      >
        <summary className={cn(SUMMARY, "gap-3 py-1.5", !edits && "ps-3.5")}>
          <span className="min-w-0 flex-1 text-sm font-medium text-foreground wrap-anywhere sm:flex-none sm:basis-1/4">
            {one.shown}
          </span>
          <span className="min-w-0 flex-1 truncate text-sm max-sm:hidden">{one.line}</span>
          {one.pill}
          <Chevron className="group-open/row:rotate-180" />
        </summary>
        <div className={cn("flex flex-col gap-3 pb-4", !edits && "ps-3.5")}>
          {one.content}
          {decision(one, inGroup, false)}
        </div>
      </details>
    </li>
  );

  const after = (
    one: GroupRows,
    index: number,
    item: (node: React.ReactNode) => React.ReactNode,
  ) => (group === one && index === afterSet && message ? item(message) : null);

  let folded = 0;
  return (
    // What gets the focus, a control or a message, is not left behind the bar of what was chosen: the bar is a row of
    // 56 px at most 12 px from the bottom, or two rows when it says the most that can be chosen; 128 px covers both.
    <section aria-labelledby={heading} className="flex flex-col gap-3 [&_*]:scroll-mb-32">
      <div>
        <h2 id={heading} className="sr-only">
          {t("title")}
          {count && ` · ${count}`}
        </h2>
        {count === null ? (
          <EmptyState
            icon={CHECKS}
            title={intro}
            titleAs="p"
            className="rounded-xl border border-dashed bg-card"
          />
        ) : (
          <p className="text-sm text-muted-foreground">{intro}</p>
        )}
        {more && <p className="text-small text-muted-foreground">{more}</p>}
      </div>
      {!inRow && !group && message}
      {/* Choosing all is above the list, and in no form: React resets a form after its action, and the box would be
          drawn empty while it is still chosen. */}
      {edits && open.length > 0 && (
        <Checkbox
          checked={chosen.length === open.length}
          indeterminate={chosen.length > 0 && chosen.length < open.length}
          disabled={full && chosen.length === 0}
          onChange={() => toggle("", open)}
          className="self-start pe-2 text-muted-foreground"
        >
          <span>{t("selectEvery", { count: open.length })}</span>
        </Checkbox>
      )}
      {/* Only once something is chosen, one row at the bottom of the screen. Before the groups, so the keyboard meets
          it on the way in, and drawn after them: nothing moves when it comes. */}
      {chosen.length > 0 && (
        <form
          action={action}
          className="sticky bottom-3 z-sticky order-last flex items-center gap-x-3 rounded-xl border bg-card py-1.5 ps-4 pe-1.5 shadow-lg"
        >
          <Target businessId={businessId} />
          {chosen.map((id) => (
            <input
              key={id}
              type="hidden"
              name="line"
              value={rows.find((row) => row.id === id)?.ids.join(",")}
            />
          ))}
          <div className="min-w-0 flex-1 text-small">
            <p className="font-medium">{t("chosen", { count: chosen.length })}</p>
            {full && <p className="text-muted-foreground">{t("max", { max: BULK_MAX })}</p>}
          </div>
          <SubmitButton
            ref={bar}
            name="decision"
            value="many"
            disabled={pending}
            label={t("approveChosen")}
            pendingLabel={t("approving")}
          />
        </form>
      )}
      {groups.map((one) => {
        if (one.group === CONFLICTS) {
          return (
            <div key={one.group} className="flex flex-col gap-3">
              {group === one && afterSet < 0 && message}
              {one.sets.map((set, index) => {
                const previous = one.sets[index - 1]?.rows.at(-1)?.id ?? "";
                return (
                  <div key={set.rows[0]!.id} className="flex flex-col gap-3">
                    <ConflictCard
                      name={set.name}
                      rows={set.rows}
                      brain={set.card?.brain ?? null}
                      partial={set.card?.partial ?? false}
                      edits={edits}
                      action={action}
                      pending={pending}
                      target={<Target businessId={businessId} />}
                      where={{ group: one.group, previous }}
                      message={
                        inRow &&
                        set.rows.some((row) => row.ids.includes(about?.id ?? "")) &&
                        message
                      }
                      link={(row) => near(row, one.group, previous)}
                    />
                    {after(one, index, (node) => node)}
                  </div>
                );
              })}
            </div>
          );
        }
        const first = folded++ === 0;
        return (
          <details
            key={one.group}
            open={first || holds(one) ? true : undefined}
            className="group/group rounded-xl border bg-card shadow-xs"
          >
            <summary
              className={cn(
                SUMMARY,
                "gap-x-3 gap-y-1 rounded-xl px-5 py-2 transition-[background-color] group-open/group:rounded-b-none hover:bg-background",
              )}
            >
              <h3 className="text-h3">{one.title}</h3>
              {one.critical && <StatusPill tone="warning">{t("critical")}</StatusPill>}
              <span className="text-small whitespace-nowrap text-muted-foreground">
                {one.count}
              </span>
              <Chevron className="ms-auto group-open/group:rotate-180" />
            </summary>
            <ul>
              {group === one && afterSet < 0 && <li className="border-t px-5 py-4">{message}</li>}
              {/* Keyed by the suggestion: when one above goes, the lines below keep their state (open stays open). */}
              {one.sets.map((set, index) => (
                <Fragment key={set.rows[0]!.id}>
                  {line(set.rows[0]!, one)}
                  {after(one, index, (node) => (
                    <li className="border-t px-5 py-4">{node}</li>
                  ))}
                </Fragment>
              ))}
            </ul>
          </details>
        );
      })}
    </section>
  );
}
