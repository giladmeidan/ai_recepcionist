"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { unstable_rethrow } from "next/navigation";
import { useTranslations } from "next-intl";
import { Button, Card, PageHeader, Skeleton } from "@aibos/ui";
import type { DiaryMode } from "../api/diary";
import type { BackAppointment, BackView } from "../api/diary-switch";
import {
  choicesFor,
  copyToGoogle,
  decisions,
  differenceOf,
  inGoogle,
  isDifferent,
  nothingLeft,
  pressOf,
  removalKeys,
  type Choices,
  type Difference,
  type Keeps,
  type Loaded,
  type Person,
  type Progress,
  type Seen,
  type Stayed,
  type SwitchProblem,
  unseenIn,
} from "../business/diary-switch";
import {
  copyBackAction,
  finishBackAction,
  leaveAction,
  loadSwitchAction,
  pressSwitchAction,
  startBackAction,
  stayAction,
} from "../business/diary-switch-actions";
import { diaryPath, integrationsPath } from "../business/sections";
import { useStillHere } from "./business-navigation";
import { useActionForm } from "./diary-staff-status";
import { CopyRunning, keyed, SwitchBack } from "./diary-switch-back";
import { SwitchToOwn } from "./diary-switch-own";
import { LinkButton, NameList, SwitchNotice, type Notice } from "./diary-switch-parts";

// The switch between Google Calendar and our own diary (T354), both ways. The page draws at once and reads what stands
// now by itself, because reading Google can take half a minute. After an answer that did not come, or one that says
// that things changed, the state is read again before anything is said. Nothing chosen here is kept in the address.

type Target = "own" | "google";
type Behind = Pick<Seen, "gone" | "not_read">;

export type View =
  | { at: "loading" }
  // Not known what stands: the read failed.
  | { at: "unknown"; notice: Notice }
  | {
      at: "own";
      seen: Seen;
      people: Person[];
      choices: Choices;
      difference: Difference | null;
      changed: boolean;
      notice: Notice | null;
    }
  | {
      at: "back";
      view: BackView;
      keeps: Keeps;
      failed: BackAppointment[];
      // What the owner was not shown before the last press (`unseenIn`): marked, and it has to be pressed again.
      fresh: string[];
      notice: Notice | null;
    }
  | { at: "copying"; progress: Progress | null }
  // `behind`: what the list that was pressed named and the move did not bring.
  | { at: "done"; to: Target; left: boolean; behind: Behind | null }
  // Null: no answer said what became of the copies.
  | { at: "stayed"; stay: Stayed | null; notice: Notice | null };

export type Busy = "press" | "again" | "stay" | "leave" | null;

// Refusals that say that what the page shows is no longer so.
const STALE = [
  "already_ours",
  "already_google",
  "person_not_active",
  "no_google",
  "not_paused",
  "google_unreadable",
  "google_connected",
];
const isStale = (problem: SwitchProblem) =>
  problem.status === "unavailable" ||
  (problem.status === "refused" && STALE.includes(problem.reason));

// In our diary now, with what the list that was pressed said will not move.
const doneFrom = (before: View): View => ({
  at: "done",
  to: "own",
  left: false,
  behind: before.at === "own" ? before.seen : null,
});

// An action's answer. Null: the browser is on its way elsewhere (sign-in), and there is nothing to do here.
async function answerOf<T>(call: Promise<T>): Promise<T | { status: "unavailable" } | null> {
  try {
    return await call;
  } catch (error) {
    try {
      unstable_rethrow(error);
    } catch {
      return null;
    }
    return { status: "unavailable" };
  }
}

// What is not as the owner saw it when they pressed. It is the first thing to read, for the next press accepts it.
export const mustSee = (view: View) =>
  (view.at === "own" && view.changed) || (view.at === "back" && view.fresh.length > 0);

// To what is said now (`data-said`), or to the title. Where the focus still has a place it stays, unless this must be
// seen: a button that is on again takes the focus back (`useFocusBack`) and can be far below the notice.
export function focusSaid(main: HTMLElement, active: Element, must: boolean) {
  if (!must && active.tagName !== "BODY") return;
  const said = main.querySelector<HTMLElement>("[data-said]") ?? main.querySelector("h1");
  said?.focus({ preventScroll: must });
  if (must) said?.scrollIntoView({ block: "center" });
}

export function DiarySwitchScreen({
  businessId,
  timeZone,
  mode,
  local,
}: {
  businessId: string;
  timeZone: string;
  // The calendar in use when the page was made, for the title until the state is read. Null: not known.
  mode: DiaryMode | null;
  // Our diary can be turned on in the local setup only.
  local: boolean;
}) {
  const form = useActionForm(businessId);
  const here = useStillHere();
  const [view, setView] = useState<View>({ at: "loading" });
  const [busy, setBusy] = useState<Busy>(null);
  // When what the owner pressed is gone or off, the focus goes to what took its place. Each answer is told once.
  const [told, setTold] = useState<{ must: boolean } | null>(null);
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    if (told !== null && main.current !== null) {
      focusSaid(main.current, document.activeElement ?? document.body, told.must);
    }
  }, [told]);
  const show = (next: View) => {
    setView(next);
    setBusy(null);
    setTold({ must: mustSee(next) });
  };

  // What stands now, as a view. `pressed`: what was asked for before, if anything was.
  const load = async (
    before: View,
    pressed: { want: Target | null; notice: Notice; left?: boolean; stay?: boolean } | null,
    failed: BackAppointment[] = [],
  ): Promise<View | null> => {
    const now: Loaded | null = await answerOf(loadSwitchAction(form()));
    if (now === null) return null;
    const notice = pressed?.notice ?? null;
    if (now.status === "to_own") {
      if (pressed?.want === "google") {
        return { at: "done", to: "google", left: !!pressed.left, behind: null };
      }
      const old = before.at === "own" ? before : null;
      const { seen, people } = now;
      const difference = old ? differenceOf(old.seen, seen) : null;
      return {
        at: "own",
        seen,
        people,
        choices: choicesFor(seen, people, old?.choices),
        difference,
        // After a press that did nothing, what is new since then must not be accepted unseen by the next one.
        changed: pressed !== null && difference !== null && isDifferent(difference),
        notice,
      };
    }
    if (now.status === "back") {
      if (pressed?.want === "own") return doneFrom(before);
      if (pressed?.stay && now.view.paused_at === null) {
        return { at: "stayed", stay: null, notice: null };
      }
      return {
        at: "back",
        view: now.view,
        keeps: before.at === "back" ? before.keeps : {},
        failed,
        fresh: before.at === "back" ? unseenIn(before.view, now.view) : [],
        notice,
      };
    }
    // Even this did not answer. After a press that got no answer, not even that is known.
    const unsure = now.status === "unavailable" && pressed === null;
    return {
      at: "unknown",
      notice: {
        kind: "problem",
        problem: unsure ? { status: "error" } : now,
      },
    };
  };

  const first = useRef(load);
  const open = useCallback(async () => {
    const next = await first.current({ at: "loading" }, null);
    if (next !== null) setView(next);
  }, []);
  useEffect(() => {
    void open();
  }, [open]);

  const again = async () => {
    setBusy("again");
    if (view.at === "unknown") setView({ at: "loading" });
    const next = await load(view, null);
    if (next !== null) show(next);
  };

  // A press that did not do what was asked. What may have changed is read again first.
  const settle = async (
    before: View,
    problem: SwitchProblem,
    want: Target | null,
    about: "own" | "google" | "stay",
    more: { left?: boolean; reload?: boolean } = {},
  ) => {
    const notice: Notice =
      problem.status === "unavailable" ? { kind: "lost", about } : { kind: "problem", problem };
    if (isStale(problem) || more.reload) {
      const next = await load(before, { want, notice, left: more.left, stay: about === "stay" });
      if (next !== null) show(next);
      return;
    }
    if (before.at === "own" || before.at === "back" || before.at === "stayed") {
      show({ ...before, notice });
    }
  };

  const press = async () => {
    if (view.at !== "own") return;
    setBusy("press");
    const done = await answerOf(
      pressSwitchAction(form({ press: JSON.stringify(pressOf(view.seen, view.choices)) })),
    );
    if (done === null) return;
    if (done.status === "switched") return show(doneFrom(view));
    if (done.status === "changed") {
      const { seen, people } = done;
      return show({
        at: "own",
        seen,
        people,
        choices: choicesFor(seen, people, view.choices),
        difference: differenceOf(view.seen, seen),
        changed: true,
        notice: null,
      });
    }
    await settle(view, done, "own", "own");
  };

  const copy = async () => {
    if (view.at !== "back") return;
    const before = view;
    const { keeps } = before;
    const lost = { status: "unavailable" } as const;
    let leaving = false;
    // A sign-in page on its way ends the run like a closed page.
    const call = async <T,>(run: Promise<T>) => {
      const answer = await answerOf(run);
      if (answer === null) leaving = true;
      return answer ?? lost;
    };
    const choices = JSON.stringify(decisions(before.view.conflicts, keeps));
    const removals = JSON.stringify(removalKeys(before.view));
    setView({ at: "copying", progress: null });
    setTold({ must: false });
    const end = await copyToGoogle(
      {
        start: () => call(startBackAction(form())),
        copy: (after) => call(copyBackAction(form({ after: after ?? "", choices }))),
        finish: () => call(finishBackAction(form({ choices, removals }))),
      },
      before.view,
      keeps,
      here,
      (progress) => {
        const from = inGoogle(before.view, keeps).copied;
        setView((now) => {
          const shown = now.at === "copying" ? (now.progress?.copied ?? from) : from;
          const copied = Math.min(progress.total, Math.max(shown, progress.copied));
          return { at: "copying", progress: { copied, total: progress.total } };
        });
      },
    );
    if (leaving || end.status === "left") return;
    if (end.status === "switched") {
      return show({ at: "done", to: "google", left: false, behind: null });
    }
    if (end.status === "stopped") {
      const next: View | null =
        end.view === null
          ? await load(before, null, end.failed)
          : {
              at: "back",
              view: end.view,
              keeps,
              failed: end.failed,
              fresh: unseenIn(before.view, end.view),
              notice: null,
            };
      if (next !== null) show(next);
      return;
    }
    await settle(before, end.problem, "google", "google", { reload: true });
  };

  const stay = async () => {
    setBusy("stay");
    const done = await answerOf(stayAction(form()));
    if (done === null) return;
    if (done.status === "stayed") return show({ at: "stayed", stay: done.stay, notice: null });
    await settle(view, done, null, "stay");
  };

  const leave = async () => {
    setBusy("leave");
    const done = await answerOf(leaveAction(form()));
    if (done === null) return;
    if (done.status === "switched") {
      return show({ at: "done", to: "google", left: true, behind: null });
    }
    await settle(view, done, "google", "google", { left: true });
  };

  return (
    <SwitchView
      businessId={businessId}
      timeZone={timeZone}
      mode={mode}
      local={local}
      view={view}
      busy={busy}
      main={main}
      onChoose={(choices) =>
        setView((now) => (now.at === "own" ? { ...now, choices, notice: null } : now))
      }
      onKeep={(keeps) => setView((now) => (now.at === "back" ? { ...now, keeps } : now))}
      onPress={press}
      onCopy={copy}
      onStay={stay}
      onLeave={leave}
      onAgain={again}
    />
  );
}

// The page for what is known now; no state of its own.
export function SwitchView({
  businessId,
  timeZone,
  mode,
  local,
  view,
  busy,
  main,
  onChoose,
  onKeep,
  onPress,
  onCopy,
  onStay,
  onLeave,
  onAgain,
}: {
  businessId: string;
  timeZone: string;
  mode: DiaryMode | null;
  local: boolean;
  view: View;
  busy: Busy;
  main?: React.Ref<HTMLElement>;
  onChoose: (choices: Choices) => void;
  onKeep: (keeps: Keeps) => void;
  onPress: () => void;
  onCopy: () => void;
  onStay: () => void;
  onLeave: () => void;
  onAgain: () => void;
}) {
  const t = useTranslations("Diary.switch");
  const hinted = mode === null ? "unknown" : mode === "own" ? "google" : "own";
  const to =
    view.at === "own"
      ? "own"
      : view.at === "back" || view.at === "copying" || view.at === "stayed"
        ? "google"
        : view.at === "done"
          ? view.to
          : hinted;
  const closed = view.at === "own" && !local;
  const lead =
    view.at === "own" && !closed
      ? view.seen.appointments.length + view.seen.events.length > 0
        ? t("own.lead", { count: view.seen.appointments.length + view.seen.events.length })
        : undefined
      : view.at === "back"
        ? t("back.lead")
        : undefined;

  return (
    <main ref={main} className="flex min-w-0 flex-col gap-6" data-switch={view.at}>
      <PageHeader title={t(`title.${to}`)} description={lead} titleProps={{ tabIndex: -1 }} />
      {/* Always in the page, so a screen reader hears that the wait is over. What has words or the focus of its own is
          not said twice. */}
      <p role="status" className="sr-only" data-ready>
        {busy === "again"
          ? null
          : view.at === "own" && !closed && !view.changed
            ? t("listReady")
            : view.at === "back" && view.view.paused_at === null && view.fresh.length === 0
              ? t("checked")
              : null}
      </p>
      <div className="flex flex-col gap-4">
        {view.at === "loading" && (
          <Card className="flex flex-col gap-3" aria-busy="true">
            <p role="status" className="text-sm text-muted-foreground">
              {t(`loading.${to}`)}
            </p>
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-2/3" />
          </Card>
        )}
        {view.at === "unknown" && (
          <>
            <div role="alert">
              {view.notice.kind === "problem" && view.notice.problem.status === "error" ? (
                <p className="text-sm text-destructive" data-notice="load">
                  {t("problems.load")}
                </p>
              ) : (
                <SwitchNotice businessId={businessId} notice={view.notice} />
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button type="button" loading={busy === "again"} onClick={onAgain}>
                {t("again")}
              </Button>
              <LinkButton path={integrationsPath(businessId)}>
                {t("problems.toIntegrations")}
              </LinkButton>
            </div>
          </>
        )}
        {view.at === "own" && closed && (
          <SwitchNotice
            businessId={businessId}
            notice={{ kind: "problem", problem: { status: "mode_refused" } }}
          />
        )}
        {view.at === "own" && !closed && (
          <>
            {view.changed && <Changed difference={view.difference} />}
            <SwitchToOwn
              businessId={businessId}
              timeZone={timeZone}
              seen={view.seen}
              people={view.people}
              choices={view.choices}
              difference={view.difference}
              notice={view.notice}
              busy={busy === "press" || busy === "again" ? busy : null}
              onChoose={onChoose}
              onPress={onPress}
              onAgain={onAgain}
            />
          </>
        )}
        {view.at === "back" && (
          <SwitchBack
            businessId={businessId}
            timeZone={timeZone}
            view={view.view}
            failed={view.failed}
            fresh={view.fresh}
            keeps={view.keeps}
            notice={view.notice}
            busy={busy === "press" ? null : busy}
            onKeep={onKeep}
            onCopy={onCopy}
            onStay={onStay}
            onLeave={onLeave}
            onAgain={onAgain}
          />
        )}
        {view.at === "copying" && <CopyRunning progress={view.progress} />}
        {view.at === "done" && (
          <Done
            businessId={businessId}
            timeZone={timeZone}
            to={view.to}
            left={view.left}
            behind={view.behind}
          />
        )}
        {view.at === "stayed" && (
          <StayedHere
            businessId={businessId}
            timeZone={timeZone}
            stay={view.stay}
            notice={view.notice}
            busy={busy === "stay"}
            onStay={onStay}
          />
        )}
      </div>
    </main>
  );
}

function Changed({ difference }: { difference: Difference | null }) {
  const t = useTranslations("Diary.switch.own");
  const marked = difference === null ? 0 : difference.fresh.length + difference.changed.length;
  return (
    <Card className="flex flex-col gap-1 border-warning/50 bg-warning-soft text-sm" data-changed>
      <h2 tabIndex={-1} className="self-start font-semibold text-warning" data-said>
        {t("changedTitle")}
      </h2>
      <p>{t("changedText")}</p>
      {marked > 0 && <p>{t("changedMarked", { count: marked })}</p>}
      {difference !== null && difference.left > 0 && (
        <p>{t("changedLeft", { count: difference.left })}</p>
      )}
    </Card>
  );
}

function Done({
  businessId,
  timeZone,
  to,
  left,
  behind,
}: {
  businessId: string;
  timeZone: string;
  to: Target;
  left: boolean;
  behind: Behind | null;
}) {
  const own = useTranslations("Diary.switch.own.done");
  const t = useTranslations(to === "own" ? "Diary.switch.own.done" : "Diary.switch.back.done");
  const words = useTranslations("Diary.switch");
  return (
    <Card className="flex max-w-2xl flex-col gap-3" data-done={left ? "left" : to}>
      <h2 tabIndex={-1} className="self-start text-h3 text-foreground" data-said>
        {left ? words("back.done.leftTitle") : t("title")}
      </h2>
      <p className="text-sm">{left ? words("back.done.leftText") : t("text")}</p>
      {behind !== null &&
        (
          [
            ["gone", "gone", "goneText"],
            ["not_read", "notRead", "notReadText"],
          ] as const
        ).map(([group, title, text]) =>
          behind[group].length === 0 ? null : (
            <div key={group} className="flex flex-col gap-2 border-t pt-3" data-group={group}>
              <h3 className="text-sm font-semibold">
                {own(title, { count: behind[group].length })}
              </h3>
              <p className="text-sm text-muted-foreground">{own(text)}</p>
              <NameList
                rows={behind[group].map((one) => ({ ...one, key: one.id }))}
                timeZone={timeZone}
              />
            </div>
          ),
        )}
      {behind !== null && behind.gone.length + behind.not_read.length > 0 && (
        <p className="text-sm font-medium">{own("keep")}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <LinkButton path={diaryPath(businessId)} variant={to === "own" ? "primary" : "secondary"}>
          {t("open")}
        </LinkButton>
        <LinkButton path={integrationsPath(businessId)}>
          {words("problems.toIntegrations")}
        </LinkButton>
      </div>
    </Card>
  );
}

function StayedHere({
  businessId,
  timeZone,
  stay,
  notice,
  busy,
  onStay,
}: {
  businessId: string;
  timeZone: string;
  stay: Stayed | null;
  notice: Notice | null;
  busy: boolean;
  onStay: () => void;
}) {
  const t = useTranslations("Diary.switch.back.stayed");
  const common = useTranslations("Diary.switch");
  const clean = stay !== null && nothingLeft(stay);
  const open = stay === null || stay.left.length + stay.unknown.length > 0;
  return (
    <Card className="flex max-w-2xl flex-col gap-4" data-stayed={clean ? "clean" : "left"}>
      <h2 tabIndex={-1} className="self-start text-h3 text-foreground" data-said>
        {t("title")}
      </h2>
      <p className="text-sm">{t("text")}</p>
      <p className="text-sm">{t("moved")}</p>
      {(stay === null || clean) && <p className="text-sm">{t(clean ? "clean" : "unsure")}</p>}
      {stay !== null &&
        (["left", "unknown", "edited"] as const).map((group) =>
          stay[group].length === 0 ? null : (
            <div key={group} className="flex flex-col gap-2 border-t pt-3" data-group={group}>
              <h3 className="text-sm font-semibold">
                {t(`${group}.title`, { count: stay[group].length })}
              </h3>
              <p className="text-sm text-muted-foreground">{t(`${group}.text`)}</p>
              <NameList rows={keyed(stay[group])} timeZone={timeZone} />
            </div>
          ),
        )}
      <div role="alert" className="empty:-mt-4">
        {notice !== null && <SwitchNotice businessId={businessId} notice={notice} />}
      </div>
      <div className="flex flex-wrap gap-2">
        {open && (
          <Button type="button" variant="secondary" loading={busy} onClick={onStay}>
            {t("again")}
          </Button>
        )}
        <LinkButton path={diaryPath(businessId)}>{common("own.done.open")}</LinkButton>
      </div>
    </Card>
  );
}
