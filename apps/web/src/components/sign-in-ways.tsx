"use client";

import { useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import { CodeSignInForm } from "./code-sign-in-form";
import { SignInForm } from "./sign-in-form";

export type SignInWay = "password" | "code";

// The sign-in page's two ways in (T214): the password (the default) and an emailed code, chosen with
// the design's segmented toggle (buttons with `aria-pressed`; the chosen one has the accent fill and
// border). One way is on the page at a time. Switching keeps the address the person typed: it is read
// from the way that is leaving (its field, or the hidden copy the code step holds) and handed to the
// way that arrives. The two ways' own states (an error, a code step) are not kept.
//
// `afterPassword` is what the page puts under the password way only (the link to "forgot your
// password"), made by the server page and passed as an element.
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

  const option = (value: SignInWay, label: string) => (
    <button
      type="button"
      aria-pressed={way === value}
      onClick={() => choose(value)}
      className={cn(
        "h-11 rounded-md border px-3 text-small font-medium transition-[color,background-color,border-color]",
        way === value
          ? "border-accent-border bg-accent-faint text-foreground"
          : "border-transparent text-muted-foreground hover:text-foreground",
      )}
    >
      {label}
    </button>
  );

  return (
    <div ref={root}>
      <div
        role="group"
        aria-label={t("waysLabel")}
        className="mt-6 grid grid-cols-2 gap-1 rounded-lg border border-border bg-background p-1"
      >
        {option("password", t("wayPassword"))}
        {option("code", t("wayCode"))}
      </div>
      {way === "password" ? (
        <>
          <SignInForm locale={locale} next={next} initialState={{ email, error: null }} />
          {afterPassword}
        </>
      ) : (
        <CodeSignInForm locale={locale} next={next} initialEmail={email} />
      )}
    </div>
  );
}
