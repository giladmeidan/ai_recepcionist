"use client";

import { useEffect, useId, useReducer, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Button, Checkbox, cn, Input, Label, Select } from "@aibos/ui";
import {
  answerReduce,
  arrowTarget,
  buildAnswer,
  drawableExtras,
  labelOf,
  MAX_NAME,
  MAX_SERVICES,
  startAnswer,
  type AnswerState,
  type ServicesRequirement,
  type Words,
} from "../setup/panels";
import type { PanelView } from "../setup/view";

// The answer panel under the setup agent's question (T225, spec 5): buttons or a short form the owner fills instead of
// typing. What it answers is one plain sentence in a fixed form (`setup/panels.ts`), handed to `onSend`, which is the
// composer's own send: the panel writes nothing. A panel is a `fieldset` named by the question; every control is a
// native one (buttons, checkboxes, a select, time and text fields), so the keyboard works with no script, and the
// arrow keys move between the options of a choice. The model's own words (the extra options) are drawn as text.
export type SetupAnswerProps = {
  // The requirement the question is about: the catalog's words for the panel are under it.
  requirement: string;
  panel: PanelView;
  // The question, as the group's name for a screen reader (the bubble above shows it).
  legend: string;
  // The owner is typing in the composer: the panel waits, with what was picked, until the field is empty again.
  hidden: boolean;
  // The sentence the panel sends. The panel is the owner's own tap: the composer is not given the cursor (on a phone that
  // opens the keyboard over the answer being given), `onFree` is the way to the composer.
  onSend: (sentence: string) => void;
  // "או כתבו חופשי…": the composer takes the cursor.
  onFree: () => void;
};

type Refusal = { field: string; message: string };

// The id of the control a refusal names (a field is "services.2.price"; an id has no dots to the selector's taste).
const fieldId = (ids: string, field: string): string => `${ids}-f-${field.replaceAll(".", "-")}`;

// The sticky composer covers the foot of the window on a phone: about 100 to 120 px, with room to spare (the setup
// screen's own `scroll-mb-40` at its end is the same number). A control or message the panel scrolls into view stops this
// far above the window's foot, and a panel that would reach under it is brought up to the top (review UX 1 and 2).
const COMPOSER_ROOM = 160;

const NUMBER = { inputMode: "numeric", autoComplete: "off", dir: "ltr" } as const;

export function SetupAnswer({
  requirement,
  panel,
  legend,
  hidden,
  onSend,
  onFree,
}: SetupAnswerProps) {
  const translate = useTranslations();
  const t: Words = (key, values) => (translate as unknown as Words)(key, values);
  const rtl = useLocale() === "he";
  const ids = useId();
  const [state, change] = useReducer(answerReduce, panel, startAnswer);
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  const options = useRef<(HTMLButtonElement | null)[]>([]);
  const [active, setActive] = useState(0);
  const formEl = useRef<HTMLFormElement>(null);
  const alertEl = useRef<HTMLDivElement>(null);
  const errorId = `${ids}-error`;
  // Each control the refusal can send the cursor to has the id of the name `setup/panels.ts` gives it.
  const idOf = (field: string) => fieldId(ids, field);
  const invalid = (field: string) =>
    refusal?.field === field ? { "aria-invalid": true as const, "aria-describedby": errorId } : {};

  function focusField(field: string) {
    const element = document.getElementById(idOf(field));
    if (element === null) return;
    const target = element.matches("input,select,button")
      ? element
      : element.querySelector<HTMLElement>("input,button");
    target?.focus();
  }

  // Sends the sentence, or says what is wrong, on the row, and puts the cursor there. Nothing goes out on a refusal.
  function send(next: AnswerState) {
    const built = buildAnswer(requirement, panel, next, t);
    if (built.ok) {
      setRefusal(null);
      onSend(built.sentence);
    } else {
      setRefusal({ field: built.field, message: built.message });
      focusField(built.field);
    }
  }

  // A panel is the point of a question: when it is drawn (after a turn, or on load) and would reach under the composer or
  // above the window, its top is brought up. One that is already in view is left where it is. After the chat's own
  // follow-the-end scroll, hence the timer.
  useEffect(() => {
    const later = setTimeout(() => {
      const element = formEl.current;
      if (typeof window === "undefined" || element === null || element.hidden) return;
      const box = element.getBoundingClientRect();
      if (box.top < 0 || box.bottom > window.innerHeight - COMPOSER_ROOM) {
        element.scrollIntoView?.({ block: "start" });
      }
    }, 0);
    return () => clearTimeout(later);
  }, []);

  // A refusal is read where it is: above the composer, not under it.
  useEffect(() => {
    if (refusal !== null) alertEl.current?.scrollIntoView?.({ block: "nearest" });
  }, [refusal]);

  // The field of a picked option takes the cursor.
  const picked = state.picked;
  useEffect(() => {
    if (picked !== null) document.getElementById(fieldId(ids, "detail"))?.focus();
  }, [picked, ids]);

  const kind = panel.kind;
  const optionIds = panel.options.map((option) => option.id);

  function choose(index: number) {
    const option = panel.options[index];
    if (option === undefined) return;
    const next = answerReduce(state, { type: "pick", option: option.id });
    change({ type: "pick", option: option.id });
    // An option with no field is the answer; one with a field waits for its number.
    if (!option.detail) send(next);
    else setRefusal(null);
  }

  function arrows(event: React.KeyboardEvent, index: number) {
    const target = arrowTarget(event.key, index, panel.options.length, rtl);
    if (target === null) return;
    event.preventDefault();
    setActive(target);
    options.current[target]?.focus();
  }

  const extras =
    kind === "multi" ? drawableExtras(requirement, optionIds, panel.extra_options, t) : [];

  return (
    <form
      ref={formEl}
      hidden={hidden}
      className="scroll-mt-24"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        send(state);
      }}
    >
      <fieldset
        data-testid="answer-panel"
        data-kind={kind}
        className="flex min-w-0 flex-col gap-3 rounded-xl border bg-background p-3 **:scroll-mb-40"
      >
        <legend className="sr-only">{legend}</legend>

        {(kind === "choice" || kind === "choice_detail") && (
          // A choice answers at a tap, so every button is in the tab order and the arrow keys are a bonus. A choice with a
          // field is a radio group: one stop for the group, the arrow keys inside it.
          <div
            role={kind === "choice_detail" ? "radiogroup" : undefined}
            aria-label={kind === "choice_detail" ? legend : undefined}
            className="flex flex-wrap gap-2"
          >
            {panel.options.map((option, index) => (
              <Button
                key={option.id}
                ref={(element) => {
                  options.current[index] = element;
                }}
                type="button"
                variant={state.picked === option.id ? "default" : "secondary"}
                role={kind === "choice_detail" ? "radio" : undefined}
                aria-checked={kind === "choice_detail" ? state.picked === option.id : undefined}
                tabIndex={kind === "choice_detail" ? (index === active ? 0 : -1) : undefined}
                className="h-auto min-h-11 py-2 whitespace-normal"
                onFocus={() => setActive(index)}
                onKeyDown={(event) => arrows(event, index)}
                onClick={() => choose(index)}
              >
                {labelOf(requirement, option.id, t)}
              </Button>
            ))}
          </div>
        )}

        {kind === "choice_detail" &&
          panel.options.map(
            (option) =>
              option.detail &&
              state.picked === option.id && (
                <div key={option.id} className="flex max-w-xs flex-col gap-1.5">
                  <Label htmlFor={idOf("detail")}>
                    {t(`Catalog.${requirement}.panel.${option.id}.detail`)}
                  </Label>
                  <div className="flex items-center gap-2">
                    <Input
                      id={idOf("detail")}
                      type="text"
                      {...NUMBER}
                      maxLength={6}
                      value={state.detail}
                      className="max-w-32"
                      onChange={(event) => change({ type: "detail", value: event.target.value })}
                      {...invalid("detail")}
                    />
                    <span className="text-sm text-muted-foreground">
                      {t(`Setup.answer.unit.${option.detail}`)}
                    </span>
                  </div>
                </div>
              ),
          )}

        {kind === "multi" && (
          <div id={idOf("multi")} className="flex flex-wrap gap-x-4 gap-y-1">
            {panel.options.map((option) => (
              <Checkbox
                key={option.id}
                checked={state.ticked.includes(option.id)}
                onChange={() => change({ type: "tick", id: option.id })}
              >
                {labelOf(requirement, option.id, t)}
              </Checkbox>
            ))}
            {extras.map((extra) => (
              <Checkbox
                key={extra}
                checked={state.extras.includes(extra)}
                onChange={() => change({ type: "tickExtra", text: extra })}
              >
                <span dir="auto" className="wrap-anywhere">
                  {extra}
                </span>
              </Checkbox>
            ))}
          </div>
        )}

        {kind === "week" && (
          // One grid for the week so the three columns are the same in every row (Sunday has no "same as" button and
          // would otherwise draw a wider select); not wider than a day's controls need on a desktop.
          <div className="grid max-w-xl grid-cols-[4.5rem_minmax(0,1fr)_auto]">
            {state.week.map((day, weekday) => {
              const name = t(`Setup.answer.week.day.${weekday}`);
              const at = (control: string) => `week.${weekday}.${control}`;
              return (
                <div
                  key={weekday}
                  role="group"
                  aria-labelledby={`${ids}-day-${weekday}`}
                  className="col-span-3 grid grid-cols-subgrid items-center gap-x-2 gap-y-2 border-t py-2 first:border-t-0 first:pt-0 last:pb-0"
                >
                  <span id={`${ids}-day-${weekday}`} className="text-sm font-medium">
                    {name}
                  </span>
                  <Select
                    id={idOf(at("state"))}
                    aria-labelledby={`${ids}-day-${weekday}`}
                    value={day.state === "unset" ? "" : day.state}
                    onChange={(event) =>
                      change({
                        type: "day",
                        weekday,
                        change: {
                          state: (event.target.value || "unset") as "open" | "closed" | "unset",
                        },
                      })
                    }
                    {...invalid(at("state"))}
                  >
                    <option value="">{t("Setup.answer.week.pick")}</option>
                    <option value="open">{t("DetailsForm.day.open")}</option>
                    <option value="closed">{t("DetailsForm.day.closed")}</option>
                  </Select>
                  {weekday > 0 ? (
                    <Button
                      type="button"
                      variant="ghost"
                      disabled={state.week[0]!.state === "unset"}
                      onClick={() => change({ type: "sameAsSunday", weekday })}
                    >
                      {t("Setup.answer.week.same")}
                    </Button>
                  ) : (
                    <span aria-hidden="true" />
                  )}
                  {day.state === "open" && (
                    <div className="col-span-3 grid grid-cols-2 gap-2">
                      {(["opens", "closes"] as const).map((control) => (
                        <div key={control} className="flex flex-col gap-1">
                          <Label htmlFor={idOf(at(control))} className="text-small">
                            {t(
                              control === "opens"
                                ? "DetailsForm.day.opensAt"
                                : "DetailsForm.day.closesAt",
                            )}
                          </Label>
                          <Input
                            id={idOf(at(control))}
                            type="time"
                            step={900}
                            dir="ltr"
                            value={day[control]}
                            onChange={(event) =>
                              change({
                                type: "day",
                                weekday,
                                change: { [control]: event.target.value },
                              })
                            }
                            {...invalid(at(control))}
                          />
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {kind === "services" && (
          <div className="flex flex-col gap-3">
            {state.services.map((row, index) => {
              const at = (control: string) => `services.${index}.${control}`;
              const prices = requirement !== "services.durations";
              const minutes = requirement !== "services.prices";
              return (
                <div
                  key={index}
                  role={row.named ? "group" : undefined}
                  aria-labelledby={row.named ? `${ids}-name-${index}` : undefined}
                  className="flex flex-col gap-2 border-t pt-3 first:border-t-0 first:pt-0"
                >
                  {row.named ? (
                    <p
                      id={`${ids}-name-${index}`}
                      dir="auto"
                      className="text-sm font-medium wrap-anywhere"
                    >
                      {row.name}
                    </p>
                  ) : (
                    <div className="flex flex-col gap-1">
                      <Label htmlFor={idOf(at("name"))} className="text-small">
                        {t("Setup.answer.services.name")}
                      </Label>
                      <Input
                        id={idOf(at("name"))}
                        type="text"
                        dir="auto"
                        maxLength={MAX_NAME}
                        autoComplete="off"
                        value={row.name}
                        onChange={(event) =>
                          change({ type: "service", index, change: { name: event.target.value } })
                        }
                        {...invalid(at("name"))}
                      />
                    </div>
                  )}
                  <div
                    className={cn("grid gap-2", prices && minutes ? "grid-cols-2" : "grid-cols-1")}
                  >
                    {prices && (
                      <div className="flex flex-col gap-1">
                        <Label htmlFor={idOf(at("price"))} className="text-small">
                          {t("Setup.answer.services.price")}
                        </Label>
                        <Input
                          id={idOf(at("price"))}
                          type="text"
                          {...NUMBER}
                          maxLength={6}
                          value={row.price}
                          onChange={(event) =>
                            change({
                              type: "service",
                              index,
                              change: { price: event.target.value },
                            })
                          }
                          {...invalid(at("price"))}
                        />
                      </div>
                    )}
                    {minutes && (
                      <div className="flex flex-col gap-1">
                        <Label htmlFor={idOf(at("minutes"))} className="text-small">
                          {t("Setup.answer.services.minutes")}
                        </Label>
                        <Input
                          id={idOf(at("minutes"))}
                          type="text"
                          {...NUMBER}
                          maxLength={3}
                          value={row.minutes}
                          onChange={(event) =>
                            change({
                              type: "service",
                              index,
                              change: { minutes: event.target.value },
                            })
                          }
                          {...invalid(at("minutes"))}
                        />
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
            {(requirement as ServicesRequirement) === "services.any" &&
              (state.services.length < MAX_SERVICES ? (
                <Button
                  type="button"
                  variant="ghost"
                  className="self-start"
                  onClick={() => change({ type: "addService" })}
                >
                  {t("Setup.answer.services.add")}
                </Button>
              ) : (
                <p className="text-small text-muted-foreground">{t("Setup.answer.services.max")}</p>
              ))}
          </div>
        )}

        <div ref={alertEl} role="alert" id={errorId} className="scroll-mb-40 empty:hidden">
          {refusal !== null && (
            <Alert tone="danger">
              <p>{refusal.message}</p>
            </Alert>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {kind !== "choice" && kind !== "choice_detail" && (
            <Button type="submit">{t("Setup.answer.confirm")}</Button>
          )}
          {kind === "choice_detail" && state.picked !== null && (
            <Button type="submit">{t("Setup.answer.confirm")}</Button>
          )}
          <Button type="button" variant="ghost" onClick={onFree}>
            {t("Setup.answer.free")}
          </Button>
        </div>
      </fieldset>
    </form>
  );
}
