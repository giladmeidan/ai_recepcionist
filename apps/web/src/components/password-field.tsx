"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Input, Label } from "@aibos/ui";

// A password field with a "show password" button in the label's row (T214). The button is a plain
// button that changes the field's type; the field stays `dir="ltr"` either way. Its tap area is the
// word plus an invisible `::after` that reaches 12 px above and below and 8 px to each side (44 px
// tall), so the label row stays as short as it was. While shown the field turns off autocapitalise,
// autocorrect and spell check, which a password field never has. When the form is submitted the field
// goes back to hidden, so a password that was shown is not left in clear text on a page that answers.
//
// `label` is the label's text (already translated). Everything else the field needs is passed on to
// the `Input`; the caller owns the id, the name, the autocomplete value and the described-by chain.
export function PasswordField({
  label,
  disabled,
  inputRef,
  ...input
}: Omit<React.ComponentProps<typeof Input>, "type" | "ref"> & {
  label: string;
  inputRef?: React.Ref<HTMLInputElement>;
}) {
  const t = useTranslations("AuthLook");
  const [shown, setShown] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const form = button.current?.form;
    if (!form) return;
    const hide = () => setShown(false);
    form.addEventListener("submit", hide);
    return () => form.removeEventListener("submit", hide);
  }, []);
  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <Label htmlFor={input.id}>{label}</Label>
        <button
          ref={button}
          type="button"
          disabled={disabled}
          onClick={() => setShown((value) => !value)}
          className="relative rounded-sm text-small text-muted-foreground underline underline-offset-4 after:absolute after:-inset-x-2 after:-inset-y-3 after:content-[''] hover:text-foreground disabled:pointer-events-none disabled:opacity-50"
        >
          {shown ? t("hidePassword") : t("showPassword")}
        </button>
      </div>
      <Input
        ref={inputRef}
        type={shown ? "text" : "password"}
        disabled={disabled}
        {...(shown ? { autoCapitalize: "none", autoCorrect: "off", spellCheck: false } : {})}
        {...input}
      />
    </>
  );
}
