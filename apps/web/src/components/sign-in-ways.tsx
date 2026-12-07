"use client";

import { useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import { CodeSignInForm } from "./code-sign-in-form";
import { LockIcon, MailIcon } from "./auth-icons";
import { SignInForm } from "./sign-in-form";

export type SignInWay = "password" | "code";

// The sign-in page's two ways in (T214): the password (the default) and an emailed code, chosen with
// the design's segmented toggle (buttons with `aria-pressed`; the chosen one has the accent fill and
// border). One way is on the page at a time. Switching keeps the address the person typed: it is read
// from the way that is leaving (its field, or the hidden copy the code step holds) and handed to the
// way that arrives. The two ways' own states (an error, a code step) are not kept.
//
// `afterPassword` is what the page puts with the password way only (the link to "forgot your
// password"), made by the server page and passed as an element. It sits in the row under the password
// field, across from "show password", as the design places it.
export function SignInWays({
  locale,
  next,
  afterPassword,
  initialWay = "password",
  initialEmail = "",
}: {
  locale: string;
  next: string;
  afterPassword: React.ReactNode;
  initialWay?: SignInWay;
  initialEmail?: string;
}) {
  const t = useTranslations("SignInCode");
  const [way, setWay] = useState<SignInWay>(initialWay);
  const [email, setEmail] = useState(initialEmail);
  const root = useRef<HTMLDivElement>(null);

  function choose(chosen: SignInWay) {
    if (chosen === way) return;
    const field = root.current?.querySelector<HTMLInputElement>('input[name="email"]');
    if (field) setEmail(field.value);
    setWay(chosen);
  }

  const option = (value: SignInWay, label: string, icon: React.ReactNode) => (
    <button
      type="button"
      aria-pressed={way === value}
      onClick={() => choose(value)}
      className={cn(
        "flex h-11 items-center justify-center gap-2.5 rounded-lg border px-3 text-sm font-medium transition-[color,background-color,border-color]",
        way === value
          ? "border-primary bg-accent text-foreground"
          : "border-transparent text-muted-foreground hover:text-foreground",
      )}
    >
      {icon}
      {label}
    </button>
  );

  return (
    <div ref={root}>
      <div
        role="group"
        aria-label={t("waysLabel")}
        className="mt-3 grid grid-cols-2 gap-1 rounded-xl border border-border bg-background/60 p-1"
      >
        {option("password", t("wayPassword"), <LockIcon filled className="size-4.5" />)}
        {option("code", t("wayCode"), <MailIcon className="size-4.5" />)}
      </div>
      {way === "password" ? (
        <SignInForm
          locale={locale}
          next={next}
          initialState={{ email, error: null }}
          passwordAside={afterPassword}
        />
      ) : (
        <CodeSignInForm locale={locale} next={next} initialEmail={email} />
      )}
    </div>
  );
}
