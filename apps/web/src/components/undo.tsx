"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Card, cn, EmptyState } from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import type { SavedNote } from "../business/saved-change";
import { SAVED_COOKIE } from "../business/saved-cookie";
import type { Section } from "../business/sections";
import { undoAction, type UndoState } from "../business/undo-action";
import { CHANGES_ID } from "./overview-parts";
import { BOX } from "./status-cue";
import { SubmitButton } from "./submit-button";

// Undoing one save: on the page a save ends on (`UndoOffer`, `SavedNotice`) and in the list of the last changes
// (`LastChanges`). The button goes away with what it undid, so what came of it is said in a message that gets
// the focus.
const START: UndoState = { status: "idle" };
const undo = orUnavailable<UndoState>(undoAction, (formData) => ({
  status: "kept",
  change: String(formData.get("change")),
  problem: "unavailable",
}));

// After these a second click can only be refused again.
const FINAL: readonly string[] = ["already_undone", "changed_again", "forbidden", "gone"];
const over = (state: UndoState, change: string) =>
  state.status !== "idle" &&
  state.change === change &&
  (state.status === "undone" || FINAL.includes(state.problem));

function UndoMessage({ state, className }: { state: UndoState; className?: string }) {
  const t = useTranslations("Undo");
  const message = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (state.status !== "idle") message.current?.focus();
  }, [state]);
  if (state.status !== "undone" && state.status !== "kept") return null;
  return (
    <p
      ref={message}
      tabIndex={-1}
      className={cn(
        "text-sm",
        state.status === "kept" && "font-medium text-destructive",
        className,
      )}
    >
      {state.status === "kept"
        ? t(`problems.${state.problem}`)
        : t(state.published ? "donePublished" : "done")}
    </p>
  );
}

function UndoForm({
  action,
  businessId,
  section,
  change,
  published = false,
  name,
}: {
  action: (formData: FormData) => void;
  businessId: string;
  section?: Section;
  change: string;
  published?: boolean;
  // What the button says beside its words, where there is more than one on the page.
  name?: string;
}) {
  const t = useTranslations("Undo");
  return (
    <form action={action}>
      <input type="hidden" name="locale" value={useLocale()} />
      <input type="hidden" name="business" value={businessId} />
      <input type="hidden" name="change" value={change} />
      {section && <input type="hidden" name="section" value={section} />}
      {published && <input type="hidden" name="published" value="1" />}
      <SubmitButton
        variant="secondary"
        label={t("submit")}
        pendingLabel={t("pending")}
        accessibleName={name && t("submitOf", { name })}
      />
    </form>
  );
}

// The undo of the save that was just made. `children` is what says that it was saved, until it is undone.
export function UndoOffer({
  businessId,
  section,
  change,
  onUndone,
  name,
  children,
}: {
  businessId: string;
  section: Section;
  change: string;
  // Where more than one is on the page: what the button undoes, in its accessible name.
  name?: string;
  // Told once when this change was undone. It may be an inline function: only the latest one is kept and it does not
  // restart the effect (a setter that makes a new object on each call, with a new function each render, looped).
  onUndone?: (change: string) => void;
  children?: React.ReactNode;
}) {
  const [state, action] = useActionState(undo, START);
  const undone = state.status === "undone";
  const told = useRef(onUndone);
  useEffect(() => {
    told.current = onUndone;
  });
  useEffect(() => {
    if (undone) told.current?.(change);
  }, [undone, change]);
  return (
    <div className="flex flex-col items-start gap-3">
      {!undone && children}
      {/* With `children` it is in their box. */}
      <UndoMessage state={state} className={cn(undone && !children && cn(BOX, "w-full"))} />
      {!over(state, change) && (
        <UndoForm
          action={action}
          businessId={businessId}
          section={section}
          change={change}
          name={name}
        />
      )}
    </div>
  );
}

// On the list a save or a delete came back to. `note` comes with that one request: the cookie it was in is
// deleted here, so it is gone on the next page, and the offer stays when this page is drawn again without it.
// It is said by getting the focus: the form that had it is on the page before.
export function SavedNotice({
  businessId,
  section,
  note,
}: {
  businessId: string;
  section: Section;
  note: SavedNote | null;
}) {
  const t = useTranslations();
  const [shown, setShown] = useState(note);
  if (note !== null && note.change !== shown?.change) setShown(note);
  const box = useRef<HTMLDivElement>(null);
  const change = shown?.change;
  useEffect(() => {
    if (change === undefined) return;
    document.cookie = `${SAVED_COOKIE}=; Max-Age=0; Path=${window.location.pathname}`;
    box.current?.focus();
  }, [change]);
  if (shown === null) return null;
  // The kit's success alert, with its check mark: the save went through. It is said by getting the focus.
  return (
    <Alert ref={box} tabIndex={-1} tone="success" className="max-w-2xl">
      <UndoOffer key={shown.change} businessId={businessId} section={section} change={shown.change}>
        <p>{shown.what === "saved" ? t("DetailsForm.saved") : t("Undo.deleted")}</p>
      </UndoOffer>
    </Alert>
  );
}

// The last changes, newest first, each with its undo. A role that may not edit, and a change that was changed
// again, have none. What came of an undo stays above the list when the change has left it. `content` is made on
// the server (`changes-card.tsx`).
export type ChangeRow = {
  id: string;
  // What it was, for the button; the same is in `content`.
  name: string;
  undo: "offer" | "changedAgain" | "none";
  published: boolean;
  content: React.ReactNode;
};

export function LastChanges({ businessId, changes }: { businessId: string; changes: ChangeRow[] }) {
  const t = useTranslations("Changes");
  const [state, action] = useActionState(undo, START);
  // The card is its tab's whole content (T213): with no change it says so, under what came of the last undo.
  return (
    <Card className="p-0">
      <div className="px-5 pt-4.5 pb-3.5">
        <h2 id={CHANGES_ID} tabIndex={-1} className="scroll-mt-4 text-h3">
          {t("title")}
        </h2>
        {changes.some((change) => change.undo !== "none") && (
          <p className="text-small text-muted-foreground">{t("hint")}</p>
        )}
        <UndoMessage state={state} className={cn("mt-3", state.status === "undone" && BOX)} />
      </div>
      {changes.length === 0 && (
        <EmptyState className="border-t" icon={<HistoryIcon />} title={t("empty")} titleAs="p" />
      )}
      <ul>
        {changes.map((change) => (
          <li
            key={change.id}
            className="flex flex-col gap-x-6 gap-y-3 border-t px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="min-w-0 wrap-anywhere">{change.content}</div>
            {change.undo === "changedAgain" && (
              <p className="text-small text-muted-foreground sm:max-w-56 sm:text-end">
                {t("changedAgain")}
              </p>
            )}
            {change.undo === "offer" && !over(state, change.id) && (
              <UndoForm
                action={action}
                businessId={businessId}
                change={change.id}
                published={change.published}
                name={change.name}
              />
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

// The empty list's tile (T221): a clock with a turning arrow, for "what changed lately", on the 24 px grid of the
// other empty states' icons. Decorative (the tile hides it).
function HistoryIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M4 12a8 8 0 1 0 2.35-5.65M4 4v4h4M12 8v4l3 2" />
    </svg>
  );
}
