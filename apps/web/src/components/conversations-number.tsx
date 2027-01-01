"use client";

import { startTransition, useEffect, useRef, useState } from "react";
import { unstable_rethrow } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Button } from "@aibos/ui";
import { revealPhoneAction } from "../conversations/actions";
import { answered, forChat, hidden, numberAnswer, type Reveal } from "../conversations/reveal";
import { PhoneLink } from "./diary-text";

// "הצגת המספר" (T367): an owner or an administrator opens the full number of the chat's customer, and it becomes a link
// that calls her. The chat's header and "פרטי שיחה" show the same one answer (`conversations/reveal.ts`).

export type NumberHeld = { reveal: Reveal; ask: () => void };

export function useCustomerNumber(businessId: string, chat: string | null): NumberHeld {
  const locale = useLocale();
  const [held, setHeld] = useState(() => hidden(chat));
  const current = forChat(held, chat);
  if (current !== held) setHeld(current);
  const ask = () => {
    if (chat === null) return;
    const { ticket } = current;
    setHeld((now) => answered(now, ticket, { status: "asking" }));
    const form = new FormData();
    form.set("locale", locale);
    form.set("business", businessId);
    form.set("conversation", chat);
    startTransition(async () => {
      let reveal: Reveal;
      try {
        reveal = await numberAnswer(revealPhoneAction(form));
      } catch (error) {
        // A redirect to sign-in is Next's own: it goes on.
        unstable_rethrow(error);
        reveal = { status: "failed" };
      }
      setHeld((now) => answered(now, ticket, reveal));
    });
  };
  return { reveal: current.reveal, ask };
}

export function CustomerNumber({ number }: { number: NumberHeld }) {
  const t = useTranslations("Conversations");
  const { reveal, ask } = number;
  const box = useRef<HTMLDivElement>(null);
  const pressed = useRef(false);
  useEffect(() => {
    if (reveal.status === "hidden") pressed.current = false;
    if (reveal.status !== "shown" || !pressed.current) return;
    pressed.current = false;
    // The button the person pressed is gone: the focus goes to the link, unless they moved it meanwhile.
    const active = document.activeElement;
    if (active === null || active === document.body) box.current?.querySelector("a")?.focus();
  }, [reveal]);
  const asking = reveal.status === "asking";
  return (
    <div ref={box} data-reveal={reveal.status} className="flex flex-col items-start">
      {reveal.status === "shown" ? (
        // As tall as the buttons beside it, and a target for one tap on a tablet too.
        <PhoneLink phone={reveal.phone} className="px-3 md:min-h-11" />
      ) : (
        reveal.status !== "no_phone" && (
          <Button
            type="button"
            variant="ghost"
            className="min-h-11"
            // Not `disabled`, which would drop the focus.
            aria-disabled={asking || undefined}
            onClick={() => {
              if (asking) return;
              pressed.current = true;
              ask();
            }}
          >
            {t("phone.show")}
          </Button>
        )
      )}
      <div role="status" className="text-small text-warning">
        {reveal.status === "failed" && t("phone.failed")}
        {reveal.status === "forbidden" && t("phone.forbidden")}
        {reveal.status === "no_phone" && t("list.noNumber")}
      </div>
    </div>
  );
}
