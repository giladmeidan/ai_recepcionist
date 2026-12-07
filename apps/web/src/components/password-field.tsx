"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Input, Label, cn } from "@aibos/ui";
import { AUTH_INPUT_CLASS, IconInput } from "./auth-card";
import { LockIcon } from "./auth-icons";

// A password field with a lock icon inside it and a "show password" button under it, at the end of
// the row (T214; placed as in the owner's sign-in design, 2026-12). The button is a plain
// button that changes the field's type; the field stays `dir="ltr"` either way. Its tap area is the
// word plus an invisible `::after` that reaches 12 px above and below and 8 px to each side (44 px
// tall), so the row under the field stays short. While shown the field turns off autocapitalise,
// autocorrect and spell check, which a password field never has. When the form is submitted the field
// goes back to hidden, so a password that was shown is not left in clear text on a page that answers.
//
// `label` is the label's text (already translated). Everything else the field needs is passed on to
// the `Input`; the caller owns the id, the name, the autocomplete value and the described-by chain.
export function PasswordField({
  label,
  disabled,
  inputRef,
  className,
  aside,
  ...input
}: Omit<React.ComponentProps<typeof Input>, "type" | "ref"> & {
  label: string;
  /** Shown at the start of the row under the field, across from "show password" (sign-in's
      "forgot your password?" link, as the design places it). */
  aside?: React.ReactNode;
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
      <Label htmlFor={input.id}>{label}</Label>
      <IconInput icon={<LockIcon />}>
        <Input
          ref={inputRef}
          type={shown ? "text" : "password"}
          disabled={disabled}
          className={cn(AUTH_INPUT_CLASS, className)}
          {...(shown ? { autoCapitalize: "none", autoCorrect: "off", spellCheck: false } : {})}
          {...input}
        />
      </IconInput>
      <div
        className={cn("mt-0.5 flex items-center gap-3", aside ? "justify-between" : "justify-end")}
      >
        {aside}
        <button
          ref={button}
          type="button"
          disabled={disabled}
          onClick={() => setShown((value) => !value)}
          className="relative rounded-sm text-small text-primary underline underline-offset-4 after:absolute after:-inset-x-2 after:-inset-y-3 after:content-[''] hover:text-primary-hover disabled:pointer-events-none disabled:opacity-50"
        >
          {shown ? t("hidePassword") : t("showPassword")}
        </button>
      </div>
    </>
  );
}
