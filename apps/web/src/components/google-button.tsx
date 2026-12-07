"use client";

import { useActionState } from "react";
import { useFormStatus } from "react-dom";
import { useTranslations } from "next-intl";
import { Button } from "@aibos/ui";
import { startGoogleAction } from "../auth/google-actions";
import type { GoogleStartState } from "../auth/google";

const START: GoogleStartState = { error: null };

// The button itself. A child of the form so that `useFormStatus` can read its pending state: it is
// disabled while the action runs (so a second press cannot start a second flow) and shows the
// pending text. Both texts are laid over each other and the one not shown is `invisible`, so the
// button keeps one width, as `SubmitButton` does. The "G" is Google's own mark, kept as the file it
// comes as (`public/google-g.svg`): a component holds no colour value, and Google's branding rules
// forbid changing the mark. It is decoration, so `alt` is empty and the text names the button. The
// button follows Google's "Continue with Google" wording, with the mark first, on the design's
// neutral outline button at the design's touch height. Google's dark-theme button has a visible
// outline (`#8E918F`), so the border is the `muted-foreground` token, the same grey, not the faint
// `border` of other outline buttons; the mark is 20 px with a 10 px gap, as Google specifies.
function Press() {
  const t = useTranslations("Google");
  const { pending } = useFormStatus();
  return (
    <Button
      type="submit"
      variant="outline"
      className="h-11 w-full gap-2.5 rounded-xl border-muted-foreground bg-background/30 hover:bg-card"
      disabled={pending}
    >
      {/* A plain image: the mark is a fixed 20 px file, which Next's image optimiser cannot improve. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/google-g.svg" alt="" width={20} height={20} aria-hidden="true" />
      <span className="inline-grid">
        <span className={pending ? "invisible col-start-1 row-start-1" : "col-start-1 row-start-1"}>
          {t("button")}
        </span>
        <span
          className={pending ? "col-start-1 row-start-1" : "invisible col-start-1 row-start-1"}
          aria-hidden={!pending || undefined}
        >
          {t("pending")}
        </span>
      </span>
    </Button>
  );
}

// "Continue with Google" above the email form, then the "or" divider (T215). A form post to
// `startGoogleAction`, which sends the browser to Google through Auth, or answers the notice here
// when it cannot (Google off at Auth, Auth down, no usable `Origin`). The page shows this only when
// Auth says Google is on (`isGoogleEnabled`). `locale` and `next` travel as hidden fields; the action
// checks both again. `initialState` is for tests.
export function GoogleButton({
  locale,
  next,
  initialState = START,
}: {
  locale: string;
  next: string;
  initialState?: GoogleStartState;
}) {
  const t = useTranslations("Google");
  const [state, formAction] = useActionState(startGoogleAction, initialState);
  return (
    <div className="mt-5">
      <form action={formAction}>
        <input type="hidden" name="locale" value={locale} />
        <input type="hidden" name="next" value={next} />
        <Press />
        {/* Always in the page, empty until there is something to say (a live region that exists is
            announced reliably when its text is filled in), with no height of its own when empty. */}
        <p role="alert" className="text-small font-medium text-destructive not-empty:mt-2">
          {state.error ? t("startUnavailable") : ""}
        </p>
      </form>
      {/* Visual only: a screen reader goes from the button to the email form without a word between. */}
      <div
        className="mt-3 flex items-center gap-4 text-small text-muted-foreground"
        aria-hidden="true"
      >
        <span className="h-px flex-1 bg-border" />
        <span>{t("or")}</span>
        <span className="h-px flex-1 bg-border" />
      </div>
    </div>
  );
}
