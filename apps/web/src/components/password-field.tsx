"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Button, Input, Label } from "@aibos/ui";
import { EyeIcon, EyeOffIcon, LockIcon } from "./auth-icons";

// A password field with a lock at its start and a "show password" button at its end (T214; T217 after
// the owner's mockup). The button is a 44 px icon button inside the field that changes the field's
// type; its name is the action ("show password", then "hide password"), in visually hidden text rather
// than `aria-label`, so a search by label for the field's own name ("Password") finds the field alone.
// The text typed stays `dir="ltr"` either way; the lock and the eye follow the page (the kit's `Input`
// with an end action, T221), so the eye is at the end of the line in both languages: the left of a
// Hebrew page, as in the owner's mockup. While shown the field turns off autocapitalise, autocorrect and spell check, which a
// password field never has. When the form is submitted the field goes back to hidden, so a password
// that was shown is not left in clear text on a page that answers.
//
// `label` is the label's text (already translated). Everything else the field needs is passed on to
// the `Input`; the caller owns the id, the name, the autocomplete value and the described-by chain.
export function PasswordField({
  label,
  disabled,
  inputRef,
  ...input
}: Omit<React.ComponentProps<typeof Input>, "type" | "ref" | "startIcon" | "endAction"> & {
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
      <Label htmlFor={input.id}>{label}</Label>
      <Input
        ref={inputRef}
        type={shown ? "text" : "password"}
        disabled={disabled}
        startIcon={<LockIcon />}
        endAction={
          <Button
            ref={button}
            type="button"
            variant="ghost"
            disabled={disabled}
            onClick={() => setShown((value) => !value)}
            className="size-11 px-0 hover:bg-transparent active:bg-transparent"
          >
            {shown ? <EyeOffIcon /> : <EyeIcon />}
            <span className="sr-only">{shown ? t("hidePassword") : t("showPassword")}</span>
          </Button>
        }
        {...(shown ? { autoCapitalize: "none", autoCorrect: "off", spellCheck: false } : {})}
        {...input}
      />
    </>
  );
}
