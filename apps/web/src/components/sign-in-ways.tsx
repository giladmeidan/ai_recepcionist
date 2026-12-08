"use client";

import { useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { SegmentedControl } from "@aibos/ui";
import { EnvelopeIcon, LockIcon } from "./auth-icons";
import { CodeSignInForm } from "./code-sign-in-form";
import { SignInForm } from "./sign-in-form";

export type SignInWay = "password" | "code";

// The sign-in page's two ways in (T214): the password (the default) and an emailed code, chosen with
// the kit's `SegmentedControl` (T217, after the owner's mockup): a named radio group, one Tab stop,
// the arrow keys between the two, a lock and an envelope before the words. It is controlled: the way
// is this component's state. One way is on the page at a time. Switching keeps the address the person
// typed: it is read from the way that is leaving (its field, or the hidden copy the code step holds)
// and handed to the way that arrives. The two ways' own states (an error, a code step) are not kept.
// The radios are outside both forms, so they are never sent with one.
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

  return (
    <div ref={root}>
      <SegmentedControl
        name="sign-in-way"
        aria-label={t("waysLabel")}
        value={way}
        onValueChange={(value) => choose(value as SignInWay)}
        className="mt-6 grid w-full"
        options={[
          { value: "password", label: t("wayPassword"), icon: <LockIcon /> },
          { value: "code", label: t("wayCode"), icon: <EnvelopeIcon /> },
        ]}
      />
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
