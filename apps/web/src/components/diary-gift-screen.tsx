"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Button,
  Card,
  ConfirmDialog,
  FieldError,
  FieldHint,
  Input,
  Label,
  PageHeader,
} from "@aibos/ui";
import type { GiftRuleView, GiftTermsView, SuggestedGift } from "../api/diary-gift";
import { gapOf, GIFT_LENGTH, monthsUntil, ruleKey, VISITS } from "../business/diary-gift";
import { saveGiftAction, type GiftState } from "../business/diary-gift-actions";
import { askGiftSuggestion, type AiState } from "../business/diary-gift-suggest";
import { getPathname } from "../i18n/navigation";
import { DiaryStatus, useActionForm, useDiaryAction, useFocusBack } from "./diary-staff-status";

// "מתנה ללקוח קבוע" (T373): after how many visits, what is given, and on or off. The owner and an administrator save;
// an operator and a viewer read. The number has a plain suggestion worked out from the diary, with what each number
// would have given, and on a press one from the AI, which fills the form and saves nothing. The customers in the middle
// of the count are said before a changed number is saved and before the gift is turned off. No customer is told.

const BOX = "flex flex-col gap-2 rounded-xl border border-accent-border bg-accent-faint p-4";
// A number to choose, and the same numbers for who only reads: flat, with the stored one marked.
const CHOICE =
  "cursor-pointer border-input bg-card text-foreground has-checked:border-primary has-checked:bg-primary has-checked:text-primary-foreground has-disabled:cursor-default";
const READ =
  "border-transparent text-muted-foreground has-checked:border-input has-checked:bg-muted has-checked:text-foreground";

export function DiaryGiftGoogle() {
  const t = useTranslations("Diary.gift");
  return (
    <main className="flex flex-col gap-4">
      <PageHeader title={t("title")} />
      <Alert tone="info">
        <p>{t("google")}</p>
      </Alert>
    </main>
  );
}

// Why a number, from the diary: how often a returning customer comes, when the gift would arrive, and what it would
// have given. The plain suggestion and the AI's are explained by these same sentences.
function NumberTerms({
  terms,
  visits,
  live = false,
}: {
  terms: GiftTermsView;
  visits: number;
  // The number can be changed under the sentences: they are said when they change.
  live?: boolean;
}) {
  const t = useTranslations("Diary.gift.suggestion");
  const gap = terms.gap_days === null ? null : gapOf(terms.gap_days);
  const months = terms.gap_days === null ? null : monthsUntil(visits, terms.gap_days);
  const replay = terms.replay.find((row) => row.visits === visits);
  return (
    <>
      {gap !== null && (
        <p className="text-sm">
          {t(gap.unit === "weeks" ? "gapWeeks" : "gapDays", { count: gap.count })}
        </p>
      )}
      {/* In the page from the start: these two change with the number. */}
      <div aria-live={live ? "polite" : undefined} className="flex flex-col gap-2 text-sm">
        {months !== null && <p>{t("wait", { visits, months })}</p>}
        {replay !== undefined && (
          <p data-replay>
            {t.rich("replay", {
              visits,
              gifts: replay.gifts,
              total: terms.recent_visits,
              b: (chunks) => <b className="font-semibold">{chunks}</b>,
            })}
          </p>
        )}
      </div>
    </>
  );
}

// The terms code worked out, for the number chosen now. `started`: nothing is stored, and the number chosen for the
// owner is the suggested one.
function PlainTerms({
  terms,
  visits,
  started,
}: {
  terms: GiftTermsView | null;
  visits: number | null;
  started: boolean;
}) {
  const t = useTranslations("Diary.gift.suggestion");
  if (terms === null) {
    return (
      <div className={BOX} data-terms="failed">
        <p className="text-sm">{t("loadError")}</p>
      </div>
    );
  }
  if (terms.little_data) {
    return (
      <div className={BOX} data-terms="little">
        <h3 className="text-h3 text-foreground">{t("littleTitle")}</h3>
        <p className="text-sm">
          {started ? t("littleText", { count: terms.suggested }) : t("littleStored")}
        </p>
      </div>
    );
  }
  return (
    <div className={BOX} data-terms="data">
      <h3 className="text-h3 text-foreground">{t("title", { count: terms.suggested })}</h3>
      <NumberTerms terms={terms} visits={visits ?? terms.suggested} live />
      {terms.under_a_year && <p className="text-small text-muted-foreground">{t("underAYear")}</p>}
    </div>
  );
}

// What the AI suggested: a number, explained from the diary, and the gift. The gift is a model's text: drawn as text
// only.
export function AiSuggestion({
  suggestion,
  terms,
  busy = false,
  onUse,
  onDrop,
}: {
  suggestion: SuggestedGift;
  // The diary's history, as the page holds it.
  terms: GiftTermsView;
  // A save is on its way: the fields it would fill are held.
  busy?: boolean;
  onUse: () => void;
  onDrop: () => void;
}) {
  const t = useTranslations("Diary.gift.ai");
  const title = useRef<HTMLHeadingElement>(null);
  // It comes long after the press. The focus goes to it only from where the press left it (the button that asked is
  // gone, so that is the page itself): whoever went on to a field stays there.
  useEffect(() => {
    const at = document.activeElement;
    if (at === null || at === document.body) title.current?.focus();
  }, []);
  return (
    <div className={BOX} data-ai="suggestion">
      <h3 ref={title} tabIndex={-1} className="text-h3 text-foreground">
        {t("title", { count: suggestion.visits })}
      </h3>
      <p className="text-sm font-medium wrap-anywhere">
        {t.rich("gift", { gift: () => <bdi>{suggestion.gift}</bdi> })}
      </p>
      <NumberTerms terms={terms} visits={suggestion.visits} />
      <div className="flex flex-wrap gap-2">
        <Button type="button" disabled={busy} onClick={onUse}>
          {t("use")}
        </Button>
        <Button type="button" variant="ghost" onClick={onDrop}>
          {t("drop")}
        </Button>
      </div>
      <p className="text-small text-muted-foreground">{t("note")}</p>
    </div>
  );
}

export function DiaryGiftScreen({
  businessId,
  manage,
  rule,
  terms,
}: {
  businessId: string;
  // The owner or an administrator.
  manage: boolean;
  rule: GiftRuleView;
  // Null: they could not be read. The form is still here.
  terms: GiftTermsView | null;
}) {
  const t = useTranslations("Diary.gift");
  const locale = useLocale();
  const router = useRouter();
  const format = useFormatter();
  const actionForm = useActionForm(businessId);
  const id = useId();
  // Never set: the suggestion is chosen for who can save; a reader sees no number as if it were set.
  const chosen = () => rule.visits ?? (manage ? (terms?.suggested ?? null) : null);
  const stored = ruleKey(rule);
  const [base, setBase] = useState(stored);
  const [visits, setVisits] = useState<number | null>(chosen);
  const [words, setWords] = useState(rule.gift ?? "");
  const [problems, setProblems] = useState<string[]>([]);
  const [asking, setAsking] = useState(false);
  const [used, setUsed] = useState(false);
  const [turningOff, setTurningOff] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const said = useRef<HTMLDivElement>(null);
  const ask = useRef<HTMLButtonElement>(null);
  const dropped = useRef(false);

  // What is stored changed (saved here, or by someone else): the fields show it.
  if (base !== stored) {
    setBase(stored);
    setVisits(chosen());
    setWords(rule.gift ?? "");
    setProblems([]);
  }

  const [state, save, saving, reset] = useDiaryAction<GiftState>(saveGiftAction, (next) => {
    setTurningOff(false);
    if (next.status === "invalid") setProblems(next.fields);
  });
  const [ai, setAi] = useState<AiState>({ status: "idle" });
  const [suggesting, setSuggesting] = useState(false);
  const press = useFocusBack(saving);
  // No suggestion: the button that asked is still there, and gets the focus it lost while it loaded.
  const pressAsk = useFocusBack(suggesting);
  const resetAi = () => setAi({ status: "idle" });
  const suggest = async () => {
    setSuggesting(true);
    const url = getPathname({ href: `/businesses/${businessId}/diary/gift/suggest`, locale });
    const next = await askGiftSuggestion(url);
    setAi(next);
    setSuggesting(false);
    // The page is not what it was: read it again, which says why (or goes to sign-in).
    if (["signed_out", "gone", "diary_off"].includes(next.status)) router.refresh();
  };
  const suggestion = ai.status === "suggested" ? ai.suggestion : null;
  const noSuggestion =
    (ai.status === "suggested" && suggestion === null) ||
    ["unavailable", "error", "gone"].includes(ai.status);

  // The button that turned it off is gone with the state it was in: the focus goes to what is said.
  useEffect(() => {
    if (state.status !== "saved" && state.status !== "changed") return;
    const at = document.activeElement;
    if (at === null || at === document.body) said.current?.focus();
  }, [state, stored]);
  // "No, thanks": the card is gone, and the focus goes back to the button that asked.
  useEffect(() => {
    if (!dropped.current || suggestion !== null) return;
    dropped.current = false;
    ask.current?.focus();
  }, [suggestion]);

  // "Saved" is about what was saved, not about what is chosen after it.
  const change = () => {
    if (state.status !== "idle") reset();
    setProblems([]);
    setUsed(false);
  };
  const send = (on: boolean, values: { visits: number | null; gift: string }) => {
    setProblems([]);
    setUsed(false);
    save(actionForm({ visits: `${values.visits}`, gift: values.gift, on: `${on}`, was: stored }));
  };
  const use = (one: SuggestedGift) => {
    change();
    setVisits(one.visits);
    setWords(one.gift);
    setUsed(true);
    resetAi();
    input.current?.focus();
  };

  const since =
    rule.since === null
      ? ""
      : format.dateTime(new Date(`${rule.since}T12:00:00Z`), {
          day: "numeric",
          month: "long",
          year: "numeric",
          timeZone: "UTC",
        });
  const changed = rule.on && visits !== rule.visits;
  // Typed or chosen and not saved: turning off saves the stored values only.
  const unsaved = visits !== rule.visits || words.trim() !== (rule.gift ?? "");
  const problem = (field: "visits" | "gift") => (
    <FieldError id={`${id}-${field}-error`} role="alert">
      {problems.includes(field) ? t(`problems.${field}`) : null}
    </FieldError>
  );

  return (
    <main className="flex max-w-3xl flex-col gap-4">
      <PageHeader title={t("title")} description={t("lead")} />
      {!manage && (
        <p className="text-small text-muted-foreground" data-read-only>
          {t("readOnly")}
        </p>
      )}
      <div data-state={rule.on ? "on" : "off"} className="text-sm">
        <p className="font-medium text-foreground">
          {rule.on ? t("on", { date: since }) : t("off")}
        </p>
        {!rule.on && manage && <p className="text-muted-foreground">{t("offNote")}</p>}
      </div>

      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          send(true, { visits, gift: words });
        }}
      >
        <fieldset disabled={!manage} className="flex min-w-0 flex-col gap-4">
          <Card className="flex flex-col gap-4">
            <h2 id={`${id}-visits`} className="text-h3 text-foreground">
              {t("visitsTitle")}
            </h2>
            <div
              role="radiogroup"
              aria-labelledby={`${id}-visits`}
              aria-describedby={problems.includes("visits") ? `${id}-visits-error` : undefined}
              className="flex flex-wrap gap-2"
            >
              {VISITS.map((n) => (
                <label
                  key={n}
                  data-read-only-visits={manage ? undefined : ""}
                  className={`relative flex size-12 items-center justify-center rounded-lg border text-base font-semibold tabular-nums ${manage ? CHOICE : READ}`}
                >
                  <input
                    type="radio"
                    name="visits"
                    value={n}
                    checked={visits === n}
                    disabled={saving}
                    onChange={() => {
                      change();
                      setVisits(n);
                    }}
                    className="absolute inset-0 cursor-[inherit] appearance-none rounded-[inherit]"
                  />
                  {n}
                </label>
              ))}
            </div>
            {problem("visits")}
            <div role="status" className={changed ? undefined : "sr-only"}>
              {changed && (
                <Alert tone="warning" data-middle>
                  <p>
                    {t("middle", { count: rule.in_the_middle })} {t("changed")}
                  </p>
                </Alert>
              )}
            </div>
            <PlainTerms terms={terms} visits={visits} started={manage && rule.visits === null} />
            {manage && terms !== null && !terms.little_data && (
              <div className="flex flex-col items-start gap-2">
                {suggestion === null ? (
                  <Button
                    ref={ask}
                    type="button"
                    variant="secondary"
                    loading={suggesting}
                    onClick={(event) => {
                      change();
                      resetAi();
                      pressAsk(event.currentTarget);
                      void suggest();
                    }}
                  >
                    {t("ai.ask")}
                  </Button>
                ) : (
                  <div className="w-full">
                    <AiSuggestion
                      suggestion={suggestion}
                      terms={terms}
                      busy={saving}
                      onUse={() => use(suggestion)}
                      onDrop={() => {
                        dropped.current = true;
                        resetAi();
                      }}
                    />
                  </div>
                )}
                <p role="status" className={suggesting || noSuggestion ? "text-sm" : "sr-only"}>
                  {suggesting ? t("ai.working") : noSuggestion ? t("ai.none") : null}
                </p>
                {!noSuggestion && ai.status !== "signed_out" && <DiaryStatus state={ai} />}
              </div>
            )}
          </Card>

          <Card className="flex flex-col gap-2">
            <h2 className="text-h3 text-foreground">{t("giftTitle")}</h2>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-gift`}>{t("giftLabel")}</Label>
              <Input
                ref={input}
                id={`${id}-gift`}
                name="gift"
                autoComplete="off"
                maxLength={GIFT_LENGTH}
                dir={words === "" ? undefined : "auto"}
                placeholder={manage ? t("giftPlaceholder") : undefined}
                value={words}
                // Held while a save is on its way: what is typed then would be written over by what comes back.
                readOnly={saving}
                onChange={(event) => {
                  change();
                  setWords(event.target.value);
                }}
                aria-invalid={problems.includes("gift") ? true : undefined}
                aria-describedby={
                  [problems.includes("gift") && `${id}-gift-error`, manage && `${id}-hint`]
                    .filter(Boolean)
                    .join(" ") || undefined
                }
              />
              {manage && <FieldHint id={`${id}-hint`}>{t("giftHint")}</FieldHint>}
              {problem("gift")}
            </div>
            <p role="status" className={used ? "text-sm" : "sr-only"}>
              {used ? t("ai.used", { button: t(rule.on ? "save" : "enable") }) : null}
            </p>
          </Card>

          <Card className="flex flex-col gap-2">
            <h2 className="text-h3 text-foreground">{t("how.title")}</h2>
            <ul className="list-disc ps-5 text-sm text-muted-foreground">
              {(["came", "phone", "restart", "tell"] as const).map((key) => (
                <li key={key}>{t(`how.${key}`)}</li>
              ))}
            </ul>
          </Card>

          <div ref={said} tabIndex={-1} className="flex flex-col gap-2 empty:hidden">
            {state.status === "diary_off" && (
              <p role="alert" className="text-sm text-destructive">
                {t("problems.diary_off")}
              </p>
            )}
            {state.status === "changed" && (
              <p role="alert" className="text-sm text-destructive">
                {t("problems.changed")}
              </p>
            )}
            <DiaryStatus state={state} />
          </div>
          {manage && (
            <div className="flex flex-wrap gap-2">
              <Button
                type="submit"
                loading={saving && !turningOff}
                disabled={saving && turningOff}
                onClick={(event) => press(event.currentTarget)}
              >
                {t(rule.on ? "save" : "enable")}
              </Button>
              {rule.on && (
                <Button
                  type="button"
                  variant="secondary"
                  loading={saving && turningOff}
                  disabled={saving && !turningOff}
                  onClick={(event) => {
                    press(event.currentTarget);
                    setAsking(true);
                  }}
                >
                  {t("disable")}
                </Button>
              )}
            </div>
          )}
        </fieldset>
      </form>

      {manage && (
        <ConfirmDialog
          open={asking}
          onCancel={() => setAsking(false)}
          onConfirm={() => {
            setAsking(false);
            setTurningOff(true);
            // The stored number and words: turning off saves nothing that was only typed.
            send(false, { visits: rule.visits, gift: rule.gift ?? "" });
          }}
          title={t("leave.title")}
          description={[
            t("middle", { count: rule.in_the_middle }),
            t("leave.text"),
            ...(unsaved ? [t("leave.dropped")] : []),
          ].join(" ")}
          confirmLabel={t("leave.confirm")}
          cancelLabel={t("leave.cancel")}
          focusCancel
        />
      )}
    </main>
  );
}
