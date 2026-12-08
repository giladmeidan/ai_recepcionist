"use client";

import { useActionState, useEffect, useRef } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, buttonVariants, Card, cn, type AlertTone } from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import { suggestPreferencesAction, type SuggestState } from "../business/preferences-actions";
import type { FieldValue, OpenSuggestion, SuggestedField } from "../business/receptionist-view";
import { detailsPath, suggestionPath } from "../business/sections";
import { APPROVED_COOKIE } from "../business/saved-cookie";
import { decideAction, type DecisionState } from "../business/suggestion-actions";
import { getPathname } from "../i18n/navigation";
import { setupPath } from "../setup/paths";
import { useLanguageNames } from "./language-names";
import { SourceDetails } from "./source-line";
import { StatusPill } from "./status-pill";
import { SubmitButton } from "./submit-button";

// The setup agent's suggestion on the receptionist's settings (T211): the button that asks for it, and the open
// suggestions field by field beside what is written now, with the owner's words once, and the three decisions of
// the Business Brain (approve, edit and approve, reject). Two that disagree are settled on the Business Brain's
// card, not here. What each press came to is said in a message that gets the focus: a suggestion that was decided
// leaves the page, and with it the button that had the focus.

// What the decision says about where it was made (`suggestion-actions.ts`): the sign-in comes back here.
const RETURN = "receptionist";
const IDLE_SUGGEST: SuggestState = { status: "idle" };
const IDLE_DECIDE: DecisionState = { status: "idle" };
const suggest = orUnavailable<SuggestState>(suggestPreferencesAction, () => ({
  status: "failed",
  problem: "unavailable",
}));
const decide = orUnavailable<DecisionState>(decideAction, () => ({
  status: "manyKept",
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
}: {
  said: Said | null;
  answer: unknown;
  className?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (said !== null) box.current?.focus();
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

// A field that is empty now (what the agent suggests for) is its name and the suggestion: the card's hint says that
// these are for empty fields, so "written now: not filled in" is not repeated in every row. A field that holds
// something shows it beside the suggestion.
function Field({ row }: { row: SuggestedField }) {
  const t = useTranslations("Receptionist");
  const { current } = row;
  return (
    <div
      className={cn(
        "grid gap-x-6 gap-y-1 border-t py-3 first:border-t-0 first:pt-0",
        current !== null ? "sm:grid-cols-[9rem_1fr_1fr]" : "sm:grid-cols-[9rem_1fr]",
      )}
    >
      <dt className="text-small font-medium">{t(`fields.${row.field}`)}</dt>
      {current !== null && (
        <dd className="min-w-0 text-sm wrap-anywhere">
          <span className="block text-caption text-muted-foreground">
            {t("suggestion.current")}
          </span>
          <Value field={row.field} value={current} />
        </dd>
      )}
      <dd className="min-w-0 text-sm wrap-anywhere">
        {current !== null && (
          <span className="block text-caption text-muted-foreground">
            {t("suggestion.proposed")}
          </span>
        )}
        <Value field={row.field} value={row.suggested} />
        {row.isDefault && (
          <span className="mt-1.5 flex flex-col items-start gap-1">
            <StatusPill tone="neutral">{t("suggestion.default")}</StatusPill>
            <span className="text-small text-muted-foreground">{t("suggestion.defaultHint")}</span>
          </span>
        )}
      </dd>
    </div>
  );
}

function SuggestionCard({
  businessId,
  one,
  edits,
  action,
}: {
  businessId: string;
  one: OpenSuggestion;
  edits: boolean;
  action: (formData: FormData) => void;
}) {
  const t = useTranslations("Receptionist");
  const locale = useLocale();
  const body = (
    <>
      <dl aria-label={t("suggestion.fieldsLabel")}>
        {one.fields.map((row) => (
          <Field key={row.field} row={row} />
        ))}
      </dl>
      {one.quote !== null && (
        <div className="mt-4 border-t pt-4">
          <p className="mb-1 text-small font-medium">{t("suggestion.quote")}</p>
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
      )}
      {one.settle ? (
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
      ) : (
        edits && (
          <div className="mt-4 border-t pt-4">
            {!one.whole && (
              <p className="mb-3 text-small text-muted-foreground">{t("suggestion.partial")}</p>
            )}
            <div className="flex flex-wrap gap-2">
              {one.whole && (
                <SubmitButton
                  name="decision"
                  value="approve"
                  label={t("suggestion.approve")}
                  pendingLabel={t("suggestion.approving")}
                />
              )}
              <a
                href={getPathname({ href: suggestionPath(businessId, one.id), locale })}
                className={buttonVariants({ variant: "secondary" })}
              >
                {t("suggestion.edit")}
              </a>
              <SubmitButton
                name="decision"
                value="reject"
                variant="secondary"
                label={t("suggestion.reject")}
                pendingLabel={t("suggestion.rejecting")}
              />
            </div>
          </div>
        )
      )}
    </>
  );
  // Who may not decide sees the suggestion and no form.
  return (
    <Card className="min-w-0">
      {edits ? (
        <form action={action}>
          <input type="hidden" name="locale" value={locale} />
          <input type="hidden" name="business" value={businessId} />
          <input type="hidden" name="return" value={RETURN} />
          <input type="hidden" name="proposal" value={one.id} />
          <input type="hidden" name="seen" value={one.seen} />
          <input type="hidden" name="group" value="" />
          <input type="hidden" name="previous" value="" />
          {one.also.map((id) => (
            <input key={id} type="hidden" name="also" value={id} />
          ))}
          {body}
        </form>
      ) : (
        body
      )}
    </Card>
  );
}

// The words of the answer to the button.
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
      return { text: t(`problems.${state.problem}`), tone: "danger" };
    default:
      return null;
  }
}

// The words of what was decided: on this page, or on the suggestion's own page that came back here (`approved`).
function useDecided(state: DecisionState, approved: boolean): Said | null {
  const t = useTranslations("Receptionist.suggestion");
  const problems = useTranslations("Suggestions.problems");
  switch (state.status) {
    case "approved":
    case "settled":
      return { text: t("approved"), tone: "success" };
    case "rejected":
      return { text: t("rejected"), tone: "success" };
    case "decided":
      return { text: t("decided"), tone: "info" };
    case "kept":
    case "manyKept":
      return { text: problems(state.problem), tone: "danger" };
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
  const [asked, ask] = useActionState(suggest, IDLE_SUGGEST);
  const [decided, decideOne] = useActionState(decide, IDLE_DECIDE);
  // The note of an approval that came back here is for this one page: the cookie it came in is deleted.
  useEffect(() => {
    if (approved) {
      document.cookie = `${APPROVED_COOKIE}=; Max-Age=0; Path=${window.location.pathname}`;
    }
  }, [approved]);
  const askedWords = useAsked(asked, businessId);
  const decidedWords = useDecided(decided, approved);
  return (
    <section aria-labelledby="receptionist-suggest" className="flex flex-col gap-4">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <div className="min-w-0 flex-1 basis-80">
            <h2 id="receptionist-suggest" className="text-h3">
              {t("suggest.title")}
            </h2>
            <p className="text-sm text-muted-foreground">
              {t(edits ? "suggest.text" : "suggest.textReadOnly")}
            </p>
          </div>
          {edits && (
            <form action={ask}>
              <input type="hidden" name="locale" value={locale} />
              <input type="hidden" name="business" value={businessId} />
              <SubmitButton
                variant="secondary"
                label={t("suggest.button")}
                pendingLabel={t("suggest.pending")}
              />
            </form>
          )}
        </div>
        <Outcome said={askedWords} answer={asked} />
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
      <Outcome said={decidedWords} answer={decided} className="empty:-mb-4 not-empty:mt-0" />
      {open.map((one) => (
        <SuggestionCard
          key={one.id}
          businessId={businessId}
          one={one}
          edits={edits}
          action={decideOne}
        />
      ))}
    </section>
  );
}
