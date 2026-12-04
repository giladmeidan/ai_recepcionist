"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card, Checkbox, cn } from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import { APPROVED_COOKIE } from "../business/saved-cookie";
import { decideAction, type DecisionState } from "../business/suggestion-actions";
import { BULK_MAX, type Group } from "../business/suggestions";
import { LINK } from "./overview-parts";
import { BOX } from "./status-cue";
import { StatusPill } from "./status-pill";
import { SubmitButton } from "./submit-button";

// Choosing and deciding what was suggested. One decision runs at a time, so two clicks are one action: every button
// waits for the answer, which comes with the page drawn again. What came of it is a message that gets the focus (no
// live region, as in `undo.tsx`), at the suggestion it was about, or where that was.

// One suggestion. `pill` and `content` are made on the server (`waiting-suggestions.tsx`).
type Row = {
  id: string;
  // Its name, which no other on the page has.
  title: string;
  // What an approval says it was shown.
  seen: string;
  // It can be approved as it is; else only after something is filled in.
  whole: boolean;
  // It may be approved with others: only these can be chosen.
  bulk: boolean;
  href: string;
  pill: React.ReactNode;
  content: React.ReactNode;
};
// `differ`: the words above suggestions that say different things; null for one on its own.
type Set_ = { differ: string | null; rows: Row[] };
export type GroupRows = {
  group: Group;
  title: string;
  count: string;
  critical: boolean;
  sets: Set_[];
};

// What opens for the keyboard beside the box that was ticked last: from there the bar can be a whole list away.
const TO_CHOSEN =
  "sr-only focus-visible:not-sr-only focus-visible:absolute focus-visible:start-5 focus-visible:top-full focus-visible:z-20 focus-visible:h-11 focus-visible:bg-background focus-visible:px-4.5";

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

function Message({ state, titles }: { state: DecisionState; titles: Map<string, string> }) {
  const t = useTranslations("Suggestions");
  const message = useRef<HTMLDivElement>(null);
  useEffect(() => message.current?.focus(), [state]);
  if (state.status === "idle") return null;
  const refused = state.status === "kept" || state.status === "manyKept";
  // What stayed in the list, by name. One that was decided elsewhere is not there any more.
  const stayed = state.status === "many" ? state.notApproved : [];
  const named = stayed.filter(({ id }) => titles.has(id));
  return (
    <div
      ref={message}
      tabIndex={-1}
      className={cn("scroll-my-24", refused ? "text-sm font-medium text-destructive" : BOX)}
    >
      {refused ? (
        t(`problems.${state.problem}`)
      ) : state.status !== "many" ? (
        t(state.status)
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
                      name: () => <bdi>{titles.get(id)}</bdi>,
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
    </div>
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

export function WaitingList({
  businessId,
  edits,
  approved,
  count,
  intro,
  more,
  further,
  groups,
}: {
  businessId: string;
  edits: boolean;
  approved: boolean;
  // How many wait, in words; null for none.
  count: string | null;
  intro: string;
  more: string | null;
  // What is under this list, by the id on its heading.
  further: { id: string; title: string }[];
  groups: GroupRows[];
}) {
  const t = useTranslations("Suggestions");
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
  const open = groups.flatMap(rowsOf).filter((row) => row.bulk);
  const chosen = open.map((row) => row.id).filter((id) => picked.has(id));
  const full = chosen.length >= BULK_MAX;
  const [last, setLast] = useState("");
  const bar = useRef<HTMLButtonElement>(null);
  // All of `ids` that still fit, or none of them when nothing can be added. `box` is the one that was clicked.
  const toggle = (box: string, ids: string[]) => {
    setLast(box);
    const add = ids.filter((id) => !picked.has(id)).slice(0, BULK_MAX - chosen.length);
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
  const titles = new Map(groups.flatMap(rowsOf).map((row) => [row.id, row.title]));
  const message = state.status !== "idle" && <Message state={state} titles={titles} />;
  const about = "id" in state ? state : null;
  const inRow = about !== null && titles.has(about.id);
  const group = about && !inRow ? groups.find((one) => one.group === about.group) : undefined;
  const afterSet =
    group?.sets.findIndex((set) => set.rows.some((row) => row.id === about?.previous)) ?? -1;

  const row = (one: Row, inGroup: GroupRows, boxed: boolean) => {
    const rows = rowsOf(inGroup);
    const previous = rows[rows.indexOf(one) - 1]?.id ?? "";
    return (
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <div className="relative flex items-start gap-x-3">
          {edits && one.bulk && (
            <Checkbox
              aria-label={t("select", { name: one.title })}
              checked={picked.has(one.id)}
              disabled={full && !picked.has(one.id)}
              onChange={() => toggle(one.id, [one.id])}
              className="-my-2.5 -ms-3.5 -me-2.5"
            />
          )}
          {toChosen(one.id)}
          <p className="min-w-0 flex-1 text-sm font-medium wrap-anywhere">
            <bdi>{one.title}</bdi>
          </p>
          {one.pill}
        </div>
        {one.content}
        {inRow && about?.id === one.id && message}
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
            <input type="hidden" name="seen" value={one.seen} />
            <input type="hidden" name="group" value={inGroup.group} />
            <input type="hidden" name="previous" value={previous} />
            {one.whole && (
              <SubmitButton
                name="decision"
                value="approve"
                variant="secondary"
                disabled={pending}
                label={t("approve")}
                pendingLabel={t("approving")}
                accessibleName={t("approveOf", { name: one.title })}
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
      </div>
    );
  };

  return (
    // What gets the focus is not left behind the bar of what was chosen.
    <section
      aria-labelledby={heading}
      className="flex flex-col gap-4 [&_a]:scroll-mb-24 [&_button]:scroll-mb-24 [&_input]:scroll-mb-24 [&_summary]:scroll-mb-24"
    >
      <div>
        <h2 id={heading} className="text-lg font-medium">
          {t("title")}
          {count && (
            <span className="text-small font-normal whitespace-nowrap text-muted-foreground">
              {" · "}
              {count}
            </span>
          )}
        </h2>
        <p className="text-small text-muted-foreground">{intro}</p>
        {more && <p className="text-small text-muted-foreground">{more}</p>}
        {further.length > 0 && (
          <p className="flex flex-wrap items-center gap-x-4 text-small text-muted-foreground">
            {t("further")}
            {further.map(({ id, title }) => (
              <a key={id} href={`#${id}`} className={cn("inline-flex h-11 items-center", LINK)}>
                {title}
              </a>
            ))}
          </p>
        )}
      </div>
      {!inRow && !group && message}
      {/* Before the groups, so the keyboard meets it on the way in, and drawn after them: nothing moves when it
          comes. */}
      {chosen.length > 0 && (
        <form
          action={action}
          className="sticky bottom-3 z-10 order-last flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border border-accent-border bg-accent-faint px-5 py-3"
        >
          <Target businessId={businessId} />
          {chosen.map((id) => (
            <input key={id} type="hidden" name="proposal" value={id} />
          ))}
          <div className="text-sm">
            <p>{t("chosen", { count: chosen.length })}</p>
            {full && <p className="text-small">{t("max", { max: BULK_MAX })}</p>}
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
        const ids = rowsOf(one)
          .filter((r) => r.bulk)
          .map((r) => r.id);
        const some = ids.some((id) => picked.has(id));
        const all = ids.every((id) => picked.has(id));
        return (
          <Card key={one.group} className="p-0">
            <div className="relative flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-2.5">
              <h3 className="text-base font-medium">{one.title}</h3>
              {one.critical && <StatusPill tone="warning">{t("critical")}</StatusPill>}
              <span className="text-small text-muted-foreground">{one.count}</span>
              {edits && ids.length > 0 && (
                <Checkbox
                  checked={all}
                  indeterminate={some && !all}
                  disabled={full && !some}
                  onChange={() => toggle(one.group, ids)}
                  className="text-small text-muted-foreground sm:ms-auto"
                >
                  <span>
                    {t.rich("selectAll", {
                      count: ids.length,
                      group: one.title,
                      of: (text) => <span className="sr-only">{text}</span>,
                    })}
                  </span>
                </Checkbox>
              )}
              {toChosen(one.group)}
            </div>
            <ul>
              {group === one && afterSet < 0 && <li className="border-t px-5 py-4">{message}</li>}
              {one.sets.map((set, index) => (
                <SetItem
                  key={set.rows[0]!.id}
                  differ={set.differ}
                  hint={t(edits ? "differHint" : "differHintReadOnly")}
                  after={group === one && index === afterSet && message}
                >
                  {set.rows.map((r) =>
                    set.differ === null ? (
                      <div key={r.id}>{row(r, one, false)}</div>
                    ) : (
                      <li key={r.id} className="flex min-w-0 rounded-tile border bg-background p-4">
                        {row(r, one, true)}
                      </li>
                    ),
                  )}
                </SetItem>
              ))}
            </ul>
          </Card>
        );
      })}
    </section>
  );
}

// One suggestion, or those that differ, side by side as in the design's conflict card. `after` is a message.
function SetItem({
  differ,
  hint,
  after,
  children,
}: {
  differ: string | null;
  hint: string;
  after: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <>
      <li className="border-t px-5 py-4">
        {differ === null ? (
          children
        ) : (
          <>
            <p className="text-sm font-medium text-destructive">{differ}</p>
            <p className="text-small text-muted-foreground">{hint}</p>
            <ul className="mt-3 grid gap-3 lg:grid-cols-2">{children}</ul>
          </>
        )}
      </li>
      {after && <li className="border-t px-5 py-4">{after}</li>}
    </>
  );
}
