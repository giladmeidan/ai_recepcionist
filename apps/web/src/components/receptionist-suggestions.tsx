"use client";

import { Fragment, useActionState, useEffect, useId, useRef, useState } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import {
  Alert,
  buttonVariants,
  Card,
  cn,
  FieldHint,
  Label,
  SegmentedControl,
  Textarea,
  type AlertTone,
} from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import {
  decideFieldsAction,
  suggestPreferencesAction,
  type CommitProblem,
  type CommitState,
  type SuggestState,
} from "../business/preferences-actions";
import { choicesChanged, startingChoices, type Choice } from "../business/receptionist-choices";
import type { FieldValue, OpenSuggestion, SuggestedField } from "../business/receptionist-view";
import { detailsPath } from "../business/sections";
import { APPROVED_COOKIE } from "../business/saved-cookie";
import { getPathname } from "../i18n/navigation";
import { setupPath } from "../setup/paths";
import { FormContext, TextField } from "./form-fields";
import { useLanguageNames } from "./language-names";
import { Languages, ReplyLength } from "./receptionist-fields";
import { SourceDetails, SourceName } from "./source-line";
import { StatusPill } from "./status-pill";
import { SubmitButton } from "./submit-button";

// The setup agent's help on the receptionist's settings (T211, T227): the box where the owner describes the receptionist
// they want ("הצעה מהתיאור"), the button that reads the interview instead, and the open suggestions field by field.
// Each field of a suggestion is approved, edited on the spot or rejected, and "שמירת ההחלטות" commits the choices
// together; "אישור הכול" is the whole approval, offered only when it replaces nothing that is written now. Two
// suggestions that disagree are settled on the Business Brain's card, not here. What each press came to is said in a
// message that gets the focus: a suggestion that was decided leaves the page, and with it the button that had it.

const IDLE_SUGGEST: SuggestState = { status: "idle" };
const IDLE_COMMIT: CommitState = { status: "idle" };
const suggest = orUnavailable<SuggestState>(suggestPreferencesAction, () => ({
  status: "failed",
  problem: "unavailable",
}));
const commit = orUnavailable<CommitState>(decideFieldsAction, () => ({
  status: "kept",
  problem: "unavailable",
}));

// `link` is where to go when the next step is on another screen.
type Said = { text: string; tone: AlertTone; link?: { href: string; label: string } };

// A message in a live region that is always in the page, empty until there is one; it gets the focus whenever the
// state it speaks for changes (`answer` is that state, so the same words said twice are said twice). `className` is
// for where the page puts it: in a stack that has its own gap, an empty one cancels the gap above it.
function Outcome({
  said,
  answer,
  className,
  focus = true,
}: {
  said: Said | null;
  answer: unknown;
  className?: string;
  // False when the answer sends the focus elsewhere (to the row that needs a choice): the message is still said.
  focus?: boolean;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (said !== null && focus) box.current?.focus();
    // Only a new answer is news: the words alone are the same for the same kind of answer.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answer]);
  return (
    <div ref={box} tabIndex={-1} role="status" className={className ?? "not-empty:mt-4"}>
      {said && (
        <Alert tone={said.tone}>
          <p>{said.text}</p>
          {said.link && (
            <a
              href={said.link.href}
              className="inline-flex min-h-11 items-center font-medium text-brand underline underline-offset-4 hover:text-brand-hover"
            >
              {said.link.label}
            </a>
          )}
        </Alert>
      )}
    </div>
  );
}

function Value({ field, value }: { field: SuggestedField["field"]; value: FieldValue }) {
  const t = useTranslations("Receptionist");
  const names = useLanguageNames();
  if (typeof value !== "string") return <>{names(value)}</>;
  if (field === "reply_length" && ["short", "balanced", "detailed"].includes(value)) {
    return <>{t(`lengths.${value as "short" | "balanced" | "detailed"}`)}</>;
  }
  return <bdi className="whitespace-pre-line">{value}</bdi>;
}

// The control of an edit, in the kind of the field: the screen's own controls (`receptionist-fields.tsx`), started from
// what was typed so far, else from what was suggested. Their value is read from the form when it is sent (it is rendered
// only while the field is being edited), under the name of the field. React empties a form's uncontrolled fields after
// every action, so a save that failed would give the owner's edit back as the suggestion: what is typed is kept in the
// card (`value`, `onValue`) and is the control's starting value, which a reset restores.
function Editor({
  row,
  value,
  onValue,
}: {
  row: SuggestedField;
  value?: string;
  onValue: (value: string) => void;
}) {
  const t = useTranslations("Receptionist");
  const id = useId();
  const { field, suggested } = row;
  const initial = value ?? (Array.isArray(suggested) ? suggested.join("_") : suggested);
  return (
    <div
      onChange={(event) => {
        const target = event.target;
        if (
          (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) &&
          target.name === field
        ) {
          onValue(target.value);
        }
      }}
    >
      <FormContext value={{ id, values: { [field]: initial }, problems: {}, readOnly: false }}>
        {field === "reply_length" ? (
          <ReplyLength />
        ) : field === "languages" ? (
          <Languages />
        ) : (
          <TextField
            name={field}
            label={t("suggestion.editLabel", { field: t(`fields.${field}`) })}
            block={field !== "tone"}
          />
        )}
      </FormContext>
    </div>
  );
}

// One field of a suggestion: its name and source, what is written now (when something is), what is proposed, why, and
// (for who may decide) the three choices. A field that is empty now needs no "written now": the row says what it
// would be. One that replaces a held value says so and starts with no choice: it is never approved by default.
function Field({
  row,
  one,
  choice,
  onChoice,
  typed,
  onTyped,
  invalid,
  rowRef,
}: {
  row: SuggestedField;
  one: OpenSuggestion;
  // Undefined for a role that may not decide.
  choice?: Choice;
  onChoice?: (choice: Choice) => void;
  // What was typed in the inline edit so far.
  typed?: string;
  onTyped?: (value: string) => void;
  // The save came back saying this field still has no choice.
  invalid?: boolean;
  rowRef?: (element: HTMLLIElement | null) => void;
}) {
  const t = useTranslations("Receptionist");
  const name = t(`fields.${row.field}`);
  const heading = useId();
  const { current } = row;
  // The source label says where it came from; the line under the values only says what the label does not: that the
  // text is the standard one, that it is the agent's guess, or that it replaces what is written now.
  const reason = row.isDefault ? "default" : row.guessed ? "guessed" : null;
  return (
    <li
      ref={rowRef}
      data-field={row.field}
      className="flex flex-col gap-3 border-t py-4 first:border-t-0 first:pt-0 last:pb-0"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <h3 id={heading} className="text-small font-medium">
          {name}
        </h3>
        <p className="text-caption text-muted-foreground">
          {reason !== null ? (
            <StatusPill tone="neutral">{t(`suggestion.${reason}`)}</StatusPill>
          ) : (
            <SourceName source="interview" source_name={one.sourceName} />
          )}
        </p>
      </div>
      <dl className={cn("grid gap-x-6 gap-y-3", current !== null && "sm:grid-cols-2")}>
        {current !== null && (
          <div className="min-w-0 text-sm wrap-anywhere">
            <dt className="text-caption text-muted-foreground">{t("suggestion.current")}</dt>
            <dd>
              <Value field={row.field} value={current} />
            </dd>
          </div>
        )}
        <div className="min-w-0 text-sm wrap-anywhere">
          <dt className="text-caption text-muted-foreground">{t("suggestion.proposed")}</dt>
          <dd>
            <Value field={row.field} value={row.suggested} />
          </dd>
        </div>
      </dl>
      {(reason !== null || row.replaces) && (
        <p className="text-small text-muted-foreground">
          {reason !== null && t(`suggestion.reason.${reason}`)}
          {row.replaces && (
            <>
              {reason !== null && " "}
              <strong className="font-medium text-foreground">
                {t("suggestion.reason.replaces")}
              </strong>
            </>
          )}
        </p>
      )}
      {choice !== undefined && onChoice && (
        <>
          <SegmentedControl
            name={`choice.${row.field}`}
            aria-label={t("suggestion.choiceLabel", { field: name })}
            aria-invalid={invalid || undefined}
            className={cn("w-fit max-w-full", invalid && "border-destructive")}
            value={choice}
            onValueChange={(next) => onChoice(next as Choice)}
            options={(["approve", "edit", "reject"] as const).map((value) => ({
              value,
              label: t(`suggestion.choice.${value}`),
            }))}
          />
          {invalid && (
            <p className="text-small font-medium text-destructive">{t("suggestion.rowUnchosen")}</p>
          )}
          {choice === "edit" && (
            <Editor row={row} value={typed} onValue={(next) => onTyped?.(next)} />
          )}
        </>
      )}
    </li>
  );
}

// The owner's words once for the whole suggestion, from the description or the interview.
function Quote({ one }: { one: OpenSuggestion }) {
  const t = useTranslations("Receptionist");
  if (one.quote === null) return null;
  return (
    <div className="mt-4 border-t pt-4">
      <p className="mb-1 text-small font-medium">
        {t(`suggestion.quote.${one.described ? "description" : "interview"}`)}
      </p>
      <SourceDetails
        found={{
          source: "interview",
          source_name: null,
          source_place: null,
          source_date: null,
          source_date_kind: null,
          quote: one.quote,
        }}
      />
    </div>
  );
}

function SuggestionCard({
  businessId,
  one,
  edits,
  action,
  answer,
  open,
}: {
  businessId: string;
  one: OpenSuggestion;
  edits: boolean;
  action: (formData: FormData) => void;
  // The state of the save, and the fields it said still have no choice (when it was this suggestion's).
  answer: CommitState;
  open: readonly string[];
}) {
  const t = useTranslations("Receptionist");
  const locale = useLocale();
  // What was chosen for each field. A field that replaces a held value has no choice until the owner makes one.
  const [choices, setChoices] = useState<Record<string, Choice>>(() => startingChoices(one.fields));
  // What was typed in each inline edit: it outlives a save that failed (see `Editor`).
  const [typed, setTyped] = useState<Record<string, string>>({});
  const rows = useRef(new Map<string, HTMLLIElement>());
  // A save that named the fields with no choice sends the focus to the first of those rows.
  useEffect(() => {
    const first = open.find((name) => (choices[name] ?? "") === "");
    rows.current
      .get(first ?? "")
      ?.querySelector<HTMLInputElement>('input[type="radio"]')
      ?.focus();
    // Only a new answer moves the focus, not the owner's next choice.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answer]);
  const list = (
    <ul aria-label={t("suggestion.fieldsLabel")}>
      {one.fields.map((row) => (
        <Field
          key={row.field}
          row={row}
          one={one}
          choice={edits && !one.settle ? (choices[row.field] ?? "") : undefined}
          onChoice={(next) => setChoices((now) => ({ ...now, [row.field]: next }))}
          typed={typed[row.field]}
          onTyped={(next) => setTyped((now) => ({ ...now, [row.field]: next }))}
          invalid={open.includes(row.field) && (choices[row.field] ?? "") === ""}
          rowRef={(element) => {
            if (element) rows.current.set(row.field, element);
            else rows.current.delete(row.field);
          }}
        />
      ))}
    </ul>
  );
  const settle = (
    <div className="mt-4 flex flex-col items-start gap-3 border-t pt-4">
      <p className="text-sm">{t("suggestion.settle")}</p>
      {edits && (
        <a
          href={getPathname({ href: detailsPath(businessId), locale })}
          className={buttonVariants({ variant: "secondary" })}
        >
          {t("suggestion.settleLink")}
        </a>
      )}
    </div>
  );
  // Who may not decide sees the suggestion and no form.
  if (!edits || one.settle) {
    return (
      <Card className="min-w-0">
        {list}
        <Quote one={one} />
        {one.settle && settle}
      </Card>
    );
  }
  return (
    <Card className="min-w-0">
      <form action={action}>
        <input type="hidden" name="locale" value={locale} />
        <input type="hidden" name="business" value={businessId} />
        <input type="hidden" name="proposal" value={one.id} />
        <input type="hidden" name="seen" value={one.seen} />
        <input type="hidden" name="whole" value={one.whole ? "1" : ""} />
        <input type="hidden" name="stored" value={JSON.stringify(one.stored)} />
        {one.also.map((id) => (
          <input key={id} type="hidden" name="also" value={id} />
        ))}
        {one.fields.map((row) => (
          <Fragment key={row.field}>
            <input type="hidden" name="field" value={row.field} />
            <input
              type="hidden"
              name={`value.${row.field}`}
              value={JSON.stringify(row.suggested)}
            />
          </Fragment>
        ))}
        {list}
        <Quote one={one} />
        <div className="mt-4 flex flex-wrap items-center gap-3 border-t pt-4">
          <SubmitButton
            name="decision"
            value="save"
            label={t("suggestion.save")}
            pendingLabel={t("suggestion.saving")}
          />
          {/* Once a choice differs from where it started, "approve all" would override it: it is not offered. */}
          {one.whole && !one.replaces && !choicesChanged(one.fields, choices) && (
            <SubmitButton
              name="decision"
              value="all"
              variant="secondary"
              label={t("suggestion.approveAll")}
              pendingLabel={t("suggestion.approvingAll")}
            />
          )}
        </div>
      </form>
    </Card>
  );
}

// The box where the owner writes the receptionist they want, and its button. The text is the owner's and is kept
// through a press that failed (a form that is sent is emptied by React), and cleared by one that made a suggestion.
function DescribeBox({
  action,
  businessId,
  made,
  problem,
  busy,
}: {
  action: (formData: FormData) => void;
  businessId: string;
  // The answer that made a suggestion: the text it came from is spent.
  made: SuggestState | null;
  // The press said the description is the trouble.
  problem: boolean;
  busy: boolean;
}) {
  const t = useTranslations("Receptionist.suggest.describe");
  const locale = useLocale();
  const id = useId();
  const [text, setText] = useState("");
  // A new answer that made a suggestion spends the text (state adjusted while drawing, as React advises).
  const [lastMade, setLastMade] = useState(made);
  if (made !== lastMade) {
    setLastMade(made);
    if (made !== null) setText("");
  }
  return (
    <form action={action} className="mt-4 flex flex-col gap-3">
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={id}>{t("label")}</Label>
        <Textarea
          id={id}
          name="description"
          rows={4}
          value={text}
          onChange={(event) => setText(event.target.value)}
          dir={text === "" ? undefined : "auto"}
          placeholder={t("placeholder")}
          autoComplete="off"
          aria-invalid={problem || undefined}
          aria-describedby={`${id}-hint`}
        />
        <FieldHint id={`${id}-hint`}>{t("hint")}</FieldHint>
      </div>
      <SubmitButton
        className="self-start"
        label={t("button")}
        pendingLabel={t("pending")}
        disabled={busy}
      />
    </form>
  );
}

// The words of the answer to a press, and what it says of the description.
const ABOUT_DESCRIPTION: readonly string[] = ["descriptionEmpty", "descriptionLong", "invalid"];

function useAsked(state: SuggestState, businessId: string): Said | null {
  const t = useTranslations("Receptionist.suggest");
  const locale = useLocale();
  switch (state.status) {
    case "done":
      return {
        text: t(`done.${state.reason}`),
        tone: state.reason === "suggested" ? "success" : "info",
        // Nothing was said in the interview yet: the way on is that screen.
        link:
          state.reason === "no_interview"
            ? {
                href: getPathname({ href: setupPath(businessId), locale }),
                label: t("done.no_interview_link"),
              }
            : undefined,
      };
    case "failed":
      // No model wired in: not a fault of the owner's, and the form below works without it.
      return {
        text: t(`problems.${state.problem}`),
        tone: state.problem === "model_unavailable" ? "info" : "danger",
      };
    default:
      return null;
  }
}

const OWN_PROBLEMS: readonly CommitProblem[] = ["unchosen", "editEmpty", "invalid"];

// The words of what was decided: on this page, or on the suggestion's own page that came back here (`approved`).
function useDecided(state: CommitState, approved: boolean): Said | null {
  const t = useTranslations("Receptionist.suggestion");
  const problems = useTranslations("Suggestions.problems");
  const names = useTranslations("Receptionist.fields");
  const format = useFormatter();
  switch (state.status) {
    case "approved":
      return { text: t("approved"), tone: "success" };
    case "partly":
      return { text: t("partly"), tone: "success" };
    case "rejected":
      return { text: t("rejected"), tone: "success" };
    case "decided":
      return { text: t("decided"), tone: "info" };
    case "kept":
      // A field with no choice is named (and its row marked, and has the focus), so that no one scrolls to find it.
      if (state.problem === "unchosen") {
        const list = format.list((state.fields ?? []).map((field) => names(field)));
        return { text: t("problems.unchosen", { fields: list }), tone: "danger" };
      }
      return {
        text: OWN_PROBLEMS.includes(state.problem)
          ? t(`problems.${state.problem as "unchosen"}`)
          : problems(state.problem as "generic"),
        tone: "danger",
      };
    default:
      return approved ? { text: t("approved"), tone: "success" } : null;
  }
}

export function ReceptionistSuggestions({
  businessId,
  edits,
  open,
  approved,
  reviewFailed,
}: {
  businessId: string;
  edits: boolean;
  open: OpenSuggestion[];
  // One was just approved on its own page, which came back here.
  approved: boolean;
  // What waits could not be read: there may be suggestions, and the page says so.
  reviewFailed: boolean;
}) {
  const t = useTranslations("Receptionist");
  const locale = useLocale();
  const [asked, ask, asking] = useActionState(suggest, IDLE_SUGGEST);
  const [decided, decideOne] = useActionState(commit, IDLE_COMMIT);
  // The note of an approval that came back here is for this one page: the cookie it came in is deleted.
  useEffect(() => {
    if (approved) {
      document.cookie = `${APPROVED_COOKIE}=; Max-Age=0; Path=${window.location.pathname}`;
    }
  }, [approved]);
  // "There is a new suggestion, shown below" is no longer true once that suggestion was decided: the answer to the
  // press that made it is dropped when the decision comes, so the page never says two things that disagree.
  const [spent, setSpent] = useState<SuggestState | null>(null);
  const [lastDecided, setLastDecided] = useState(decided);
  if (decided !== lastDecided) {
    setLastDecided(decided);
    if (["approved", "partly", "rejected", "decided"].includes(decided.status)) setSpent(asked);
  }
  const askedWords = useAsked(asked, businessId);

  const decidedWords = useDecided(decided, approved);
  const made = asked.status === "done" && asked.reason === "suggested" ? asked : null;
  const aboutDescription = asked.status === "failed" && ABOUT_DESCRIPTION.includes(asked.problem);
  return (
    <section aria-labelledby="receptionist-suggest" className="flex flex-col gap-4">
      <Card>
        <div className="min-w-0">
          <h2 id="receptionist-suggest" className="text-h3">
            {t("suggest.title")}
          </h2>
          <p className="text-sm text-muted-foreground">
            {t(edits ? "suggest.text" : "suggest.textReadOnly")}
          </p>
        </div>
        {edits && (
          <>
            <DescribeBox
              action={ask}
              businessId={businessId}
              made={made}
              problem={aboutDescription}
              busy={asking}
            />
            <div className="mt-5 flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-t pt-4">
              <p className="min-w-0 flex-1 basis-64 text-sm text-muted-foreground">
                {t("suggest.interviewText")}
              </p>
              <form action={ask}>
                <input type="hidden" name="locale" value={locale} />
                <input type="hidden" name="business" value={businessId} />
                <SubmitButton
                  variant="secondary"
                  label={t("suggest.button")}
                  pendingLabel={t("suggest.pending")}
                  disabled={asking}
                />
              </form>
            </div>
          </>
        )}
        <Outcome said={asked === spent ? null : askedWords} answer={asked} />
      </Card>
      {reviewFailed && (
        <Alert tone="warning">
          <p>{t("reviewError")}</p>
        </Alert>
      )}
      {open.length > 0 && (
        <div>
          <h2 className="text-h3">{t("suggestion.title")}</h2>
          <p className="text-small text-muted-foreground">
            {t(edits ? "suggestion.hint" : "suggestion.hintReadOnly")}{" "}
            {t("suggestion.count", { count: open.length })}
          </p>
        </div>
      )}
      {/* A direct child of the stack: empty, it takes no room of its own, not even the stack's gap. */}
      <Outcome
        said={decidedWords}
        answer={decided}
        // The row that needs a choice gets the focus; the message is still said (it is a live region).
        focus={!(decided.status === "kept" && decided.fields?.length)}
        className="empty:-mb-4 not-empty:mt-0"
      />
      {open.map((one) => (
        <SuggestionCard
          key={one.id}
          businessId={businessId}
          one={one}
          edits={edits}
          action={decideOne}
          answer={decided}
          open={
            decided.status === "kept" && decided.proposal === one.id ? (decided.fields ?? []) : []
          }
        />
      ))}
    </section>
  );
}
