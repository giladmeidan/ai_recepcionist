"use client";

import { useState } from "react";
import { typedValues, type FormValues } from "../business/details-forms";
import { carriedValues, hasUnsaved } from "../business/receptionist-draft";

// What a form of one Save knows about what was typed and not saved (T211, `receptionist-draft.ts` has the rules).
// The fields are not controlled, so the form is read after every change; when the stored values change (a suggestion
// was approved) the fields start again from `carried`: what was typed stays and the rest is what is stored now. That
// holds until the form answers again, and a refused save before it has no say. `off` is the other forms, which have
// neither.
export function useUnsaved({
  off,
  form,
  fields,
  stored,
  state,
}: {
  off: boolean;
  form: React.RefObject<HTMLFormElement | null>;
  fields: readonly string[];
  stored: FormValues;
  // The form's last answer: a carried value belongs to the one it was made after.
  state: unknown;
}) {
  const key = JSON.stringify(stored);
  const [typed, setTyped] = useState(stored);
  const [basis, setBasis] = useState({ key, stored });
  const [carry, setCarry] = useState<{ state: unknown; values: FormValues } | null>(null);
  // Adjusting state while drawing, as React describes: the old fields are still on the page, so what they hold is
  // what the owner typed.
  if (!off && basis.key !== key) {
    const values = carriedValues(typed, basis.stored, stored, fields);
    setBasis({ key, stored });
    setTyped(values);
    setCarry({ state, values });
  }
  return {
    carried: carry !== null && carry.state === state ? carry.values : null,
    unsaved: !off && hasUnsaved(typed, stored, fields),
    // Read after the change has been drawn: the language switch's hidden field is written by that.
    onChange: () =>
      void setTimeout(() => {
        if (form.current) setTyped(typedValues({ fields }, new FormData(form.current)));
      }),
  };
}
