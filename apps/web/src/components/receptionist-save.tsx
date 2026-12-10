"use client";

import {
  createContext,
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { useTranslations } from "next-intl";
import { Alert, cn } from "@aibos/ui";
import {
  canSave,
  IDLE,
  lines,
  partsToSave,
  PARTS,
  type Part,
  type PartReport,
  type Reports,
  type Round,
} from "../business/receptionist-save";
import { formOf } from "../business/details-forms";
import { PROBLEM } from "./form-fields";
import { SubmitButton } from "./submit-button";
import { UndoOffer } from "./undo";

// The receptionist's settings page has two forms and one Save (T301, the owner's decision of 2026-12-10). Each form
// (`DetailsForm`) is still its own `<form>` with its own action; inside this group it draws no button and no news
// of its own, tells the group what it holds (`report`) and hands over its element, and this component draws the one
// Save at the bottom of the page and what came of it. `business/receptionist-save.ts` has the rules.
export type Group = {
  report: (part: Part, report: PartReport) => void;
  // A form hands over its element (null when it goes), for the Save to send it.
  register: (part: Part, form: HTMLFormElement | null) => void;
  button: React.RefObject<HTMLButtonElement | null>;
};
export const SaveGroupContext = createContext<Group | null>(null);

const START: Reports = { configuration: IDLE, preferences: IDLE };
function reduce(reports: Reports, update: { part: Part; report: PartReport }): Reports {
  const before = reports[update.part];
  const next = update.report;
  if (
    before.unsaved === next.unsaved &&
    before.pending === next.pending &&
    before.answer === next.answer
  ) {
    return reports;
  }
  return { ...reports, [update.part]: next };
}

export function SaveGroup({
  businessId,
  readOnly,
  children,
}: {
  businessId: string;
  // A viewer or an operator reads the forms and has no Save.
  readOnly: boolean;
  children: React.ReactNode;
}) {
  const t = useTranslations("DetailsForm");
  const names = useTranslations();
  // What each part is called: the same names the list of changes uses.
  const label = (part: Part) =>
    part === "configuration"
      ? names("Receptionist.configuration.changeTitle")
      : names("Details.sections.preferences.title");
  const [reports, update] = useReducer(reduce, START);
  const [round, setRound] = useState<Round>({ parts: [], before: {} });
  const [undone, setUndone] = useState<Partial<Record<Part, string>>>({});
  const forms = useRef<Partial<Record<Part, HTMLFormElement | null>>>({});
  const button = useRef<HTMLButtonElement>(null);
  const report = useCallback((part: Part, next: PartReport) => update({ part, report: next }), []);
  const register = useCallback((part: Part, form: HTMLFormElement | null) => {
    forms.current[part] = form;
  }, []);
  const group = useMemo<Group>(() => ({ report, register, button }), [report, register]);

  const pending = PARTS.some((part) => reports[part].pending);
  // Once every form has answered the focus goes to Save, which has the news just below it; a field in error has it
  // already (`useAnswerFocus`) and keeps it.
  const wasPending = useRef(false);
  useEffect(() => {
    if (
      wasPending.current &&
      !pending &&
      document.querySelector('[aria-invalid="true"]') === null
    ) {
      button.current?.focus();
    }
    wasPending.current = pending;
  }, [pending]);
  const said = lines(round, reports, undone);
  const saved = said.filter((line) => line.kind === "saved");
  const failed = said.filter((line) => line.kind === "notSaved");
  const send = () => {
    const parts = partsToSave(reports);
    if (parts.length === 0) return;
    setRound({
      parts,
      before: Object.fromEntries(parts.map((part) => [part, reports[part].answer])),
    });
    for (const part of parts) forms.current[part]?.requestSubmit();
  };
  const unsaved = PARTS.some((part) => reports[part].unsaved);

  return (
    <SaveGroupContext value={group}>
      {children}
      {!readOnly && (
        <div>
          <div role="alert" className="flex flex-col gap-1 not-empty:mb-3">
            {failed.map((line) => (
              <p key={line.part} className={cn(PROBLEM, "mt-0")}>
                {t("group.notSaved", { part: label(line.part) })}
                {line.problem && ` ${t(`problems.${line.problem}`)}`}
              </p>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <SubmitButton
              ref={button}
              type="button"
              label={t("save")}
              pendingLabel={t("pending")}
              busy={pending}
              idle={!canSave(reports)}
              onClick={send}
            />
            {/* Only what is typed and not saved yet: nothing is saved until Save. */}
            {unsaved && <p className="text-small text-muted-foreground">{t("unsaved")}</p>}
          </div>
          <div role="status" className="flex flex-col gap-3 not-empty:mt-4">
            {saved.map(
              (line) =>
                !line.undone && (
                  <Alert key={line.part} tone="success">
                    <p>{line.named ? t("group.saved", { part: label(line.part) }) : t("saved")}</p>
                  </Alert>
                ),
            )}
          </div>
          {/* One undo for each part that was saved: it undoes that part's change and nothing else. */}
          <div className="flex flex-col items-start gap-3 not-empty:mt-4">
            {saved.map(
              (line) =>
                line.change && (
                  <UndoOffer
                    key={line.change}
                    businessId={businessId}
                    section={formOf(line.part).section}
                    change={line.change}
                    name={line.named ? label(line.part) : undefined}
                    onUndone={(change) =>
                      setUndone((now) =>
                        now[line.part] === change ? now : { ...now, [line.part]: change },
                      )
                    }
                  />
                ),
            )}
          </div>
        </div>
      )}
    </SaveGroupContext>
  );
}
