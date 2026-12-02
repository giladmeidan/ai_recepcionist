"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useFormStatus } from "react-dom";
import { useTranslations } from "next-intl";
import { Input, Label } from "@aibos/ui";
import { createBusinessAction, type CreateBusinessState } from "../business/actions";
import {
  draftFromForm,
  peekDraft,
  registerDraftReader,
  startState,
} from "../business/create-draft";
import { CATEGORIES, DEFAULT_TIME_ZONE, NAME_MAX } from "../business/rules";
import { SubmitButton } from "./submit-button";

// The class list of `Input` (packages/ui/src/components/input.tsx), without its `file:` and
// `placeholder:` parts, for the native `<select>`: 44 px, 8 px radius, `bg-background`, the input
// border, 12 px inline padding, 16 px text on phones and 14 px from `sm`, and a red border when
// invalid. A copy rather than a new `NativeSelect` in `packages/ui`: no second screen needs one yet.
// `min-w-0` and `w-full` keep the 400-odd option names from widening the page. The select keeps
// `dir="ltr"` (the Latin name reads left to right), but on a right-to-left page its text is aligned to
// the start of the page like the fields above it (`rtl:text-end`: the select's own direction is
// left to right, so its end is the right side).
const SELECT_CLASS =
  "h-11 w-full min-w-0 rounded-lg border border-input bg-background px-3 text-base text-foreground transition-[color,background-color,border-color] disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive sm:text-sm rtl:text-end rtl:[text-align-last:end]";

// The design's segmented toggle (docs/design/README.md): 36 px tall, 14 px inline padding, 8 px
// radius, an outline of `border` and no fill; selected, the accent soft fill and border. The radio
// inside is visually hidden (`sr-only`), so the global `:focus-visible` outline would land on an
// invisible box: the label draws the ring itself when its radio has keyboard focus (2 px, offset 2,
// the same colour as the global rule). That adds an outline; it removes none. The chosen toggle
// also shows a check mark (`peer-checked:visible` on the icon, which follows the radio; it is `invisible`, not `hidden`, so every toggle keeps the icon's width and a choice never re-wraps the row), so the choice is
// not told by colour alone.
const TOGGLE_CLASS =
  "inline-flex h-9 cursor-pointer items-center rounded-lg border border-border px-3.5 text-small text-foreground transition-[color,background-color,border-color] select-none has-checked:border-accent-border has-checked:bg-accent has-checked:text-accent-foreground has-aria-invalid:border-destructive has-disabled:cursor-not-allowed has-disabled:opacity-50 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring";

// The text under a field is empty until there is an error, and an empty region has no height or
// margin of its own (`not-empty:`), so a fresh form has the spacing of a form with no error slot.
const REGION_CLASS = "text-small font-medium text-destructive not-empty:mt-1.5";

// The fields, the four error regions and the status line. They are a child of the form so that
// `useFormStatus` can read the form's pending state: while the action runs the fields are disabled
// (a form value is read when the form is submitted, so disabling afterwards loses nothing) and a
// polite status line says so for screen readers. Every region is always in the page, empty until
// there is an error: a live region that already exists is announced reliably when its text is
// filled in. They are not hidden with `display: none`, which would take them out of the
// accessibility tree.
function Fields({
  state,
  timeZones,
  nameRef,
  zoneRef,
  categoryRef,
  formRef,
  ids,
}: {
  state: CreateBusinessState;
  timeZones: readonly string[];
  nameRef: React.Ref<HTMLInputElement>;
  zoneRef: React.Ref<HTMLSelectElement>;
  categoryRef: React.Ref<HTMLInputElement>;
  formRef: React.Ref<HTMLParagraphElement>;
  ids: { name: string; timeZone: string; category: string; form: string };
}) {
  const t = useTranslations("CreateBusiness");
  const categories = useTranslations("Categories");
  const { pending } = useFormStatus();
  const { errors } = state;
  // The messages are looked up by key; `{max}` is the one number the rule and the field share.
  const message = (key: CreateBusinessState["errors"]["name"]) =>
    key ? t(key, { max: NAME_MAX }) : "";

  return (
    <>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="business-name">{t("nameLabel")}</Label>
        <Input
          ref={nameRef}
          id="business-name"
          name="name"
          required
          maxLength={NAME_MAX}
          autoComplete="organization"
          dir="auto"
          disabled={pending}
          defaultValue={state.name}
          aria-invalid={errors.name ? true : undefined}
          aria-describedby={errors.name ? ids.name : undefined}
        />
      </div>
      <p id={ids.name} role="alert" className={REGION_CLASS}>
        {message(errors.name)}
      </p>

      <div className="mt-4.5 flex flex-col gap-1.5">
        <Label htmlFor="business-time-zone">{t("timeZoneLabel")}</Label>
        {/* IANA names are data, not copy: they are the same in every language. */}
        {/* `key`: React does not move an uncontrolled select when its `defaultValue` changes, so after
            an error the zone the person chose would be shown as the preselected one. A new key mounts
            a fresh select with the returned zone (measured in a browser, T072). */}
        <select
          key={state.timeZone}
          ref={zoneRef}
          id="business-time-zone"
          name="time_zone"
          dir="ltr"
          disabled={pending}
          defaultValue={state.timeZone || DEFAULT_TIME_ZONE}
          aria-invalid={errors.timeZone ? true : undefined}
          aria-describedby={errors.timeZone ? ids.timeZone : undefined}
          className={SELECT_CLASS}
        >
          {timeZones.map((zone) => (
            <option key={zone} value={zone}>
              {zone}
            </option>
          ))}
        </select>
      </div>
      <p id={ids.timeZone} role="alert" className={REGION_CLASS}>
        {message(errors.timeZone)}
      </p>

      {/* `min-w-0`: a fieldset's default minimum width is its content, which would stop the toggles
          from wrapping on a phone. The group is a radio group: one stop for Tab, arrow keys inside. */}
      <fieldset
        className="mt-4.5 min-w-0"
        aria-describedby={errors.category ? ids.category : undefined}
      >
        <legend className="mb-2 text-small font-normal text-muted-foreground">
          {t("categoryLabel")}
        </legend>
        <div className="flex flex-wrap gap-2">
          {CATEGORIES.map((code, index) => (
            <label key={code} className={TOGGLE_CLASS}>
              <input
                ref={index === 0 ? categoryRef : undefined}
                type="radio"
                name="category"
                value={code}
                className="peer sr-only"
                required
                disabled={pending}
                defaultChecked={state.category === code}
                // ARIA 1.2 has no `aria-invalid` on a group, so it is on the radios.
                aria-invalid={errors.category ? true : undefined}
                aria-describedby={errors.category ? ids.category : undefined}
              />
              <svg
                aria-hidden="true"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="me-1.5 invisible size-4 shrink-0 peer-checked:visible"
              >
                <path d="M3 8.5l3.2 3.2L13 4.5" />
              </svg>
              {categories(code)}
            </label>
          ))}
        </div>
      </fieldset>
      <p id={ids.category} role="alert" className={REGION_CLASS}>
        {message(errors.category)}
      </p>

      {/* An error that is about no field (the service is unavailable, or something else went wrong),
          just above the button. */}
      <p ref={formRef} id={ids.form} role="alert" className={`${REGION_CLASS} not-empty:mt-4.5`}>
        {message(errors.form)}
      </p>

      {/* Read out, not shown: the button already shows the same text. */}
      <p role="status" className="sr-only">
        {pending ? t("pending") : ""}
      </p>
    </>
  );
}

// The create-business form. The action runs on the server; this component only shows what it
// returns. After an error the typed name, the chosen zone and the chosen category come back in the
// state, because React 19 resets the form when the action ends and an uncontrolled field shows its
// default again. After the language switch the same three values come from `create-draft.ts`
// (read while rendering, cleared by the effect below). `timeZones` is the server's list, passed in:
// the browser's own list can differ and the action checks against the server's. `noValidate`: the
// browser's messages are in the browser's language; the fields keep `required` and `maxLength`, and
// the server checks everything again.
export function CreateBusinessForm({
  locale,
  timeZones,
}: {
  locale: string;
  timeZones: readonly string[];
}) {
  const t = useTranslations("CreateBusiness");
  // Lazy and read-only: React may render twice before it commits, and the effect below clears it.
  const [first] = useState(() => startState(peekDraft(), timeZones));
  const [state, formAction] = useActionState(createBusinessAction, first);
  const ids = { name: useId(), timeZone: useId(), category: useId(), form: useId() };
  // The order of these four `useRef` calls is relied on by `create-business-focus.test.tsx`.
  const nameRef = useRef<HTMLInputElement>(null);
  const zoneRef = useRef<HTMLSelectElement>(null);
  const categoryRef = useRef<HTMLInputElement>(null);
  const formRegionRef = useRef<HTMLParagraphElement>(null);

  // The fields are disabled while the action runs, and a disabled field loses focus. After an error
  // put focus on the first field in error (name, time zone, category: the first toggle); an error
  // about no field goes to the name, which is where the person starts again. The first run is the
  // mount, which must not move focus.
  const answered = useRef(false);
  useEffect(() => {
    if (!answered.current) {
      answered.current = true;
      return;
    }
    const { errors } = state;
    const field = errors.name
      ? nameRef
      : errors.timeZone
        ? zoneRef
        : errors.category
          ? categoryRef
          : null;
    if (field) {
      field.current?.focus();
    } else if (errors.form) {
      // An error about no field: its message is below the toggles, and on a phone focusing the name
      // opens the keyboard over it. Focus the name (where the person starts again) without scrolling
      // to it, then keep the message on screen.
      nameRef.current?.focus({ preventScroll: true });
      formRegionRef.current?.scrollIntoView({ block: "nearest" });
    }
  }, [state]);

  // Lets the language switch read this form's fields; removed (and any draft cleared) on unmount.
  // `FormData` has no `name` while the form is being sent, and then nothing is kept.
  const formElRef = useRef<HTMLFormElement>(null);
  useEffect(() => {
    const formEl = formElRef.current;
    if (!formEl) return;
    return registerDraftReader(() => draftFromForm(new FormData(formEl)));
  }, []);

  return (
    <form ref={formElRef} action={formAction} noValidate>
      <input type="hidden" name="locale" value={locale} />
      <Fields
        state={state}
        timeZones={timeZones}
        nameRef={nameRef}
        zoneRef={zoneRef}
        categoryRef={categoryRef}
        formRef={formRegionRef}
        ids={ids}
      />
      <div className="mt-5">
        <SubmitButton label={t("submit")} pendingLabel={t("pending")} />
      </div>
    </form>
  );
}
