"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button, Card, cn, Input, Label } from "@aibos/ui";
import { addWebsiteAction } from "../sources/actions";
import { DAILY_UPLOAD_CAP } from "../sources/limits";
import {
  addedAs,
  readingOver,
  refusalOfWebsite,
  type SourceView,
  type WebsiteRefusal,
} from "../sources/view";

// "קריאת אתר" (T207): the address of the business's website, and the button that has it read. It is above the list of
// sources on "מוח עסקי" (the "מקורות" tab) and in the setup's sources step. The address goes to the API as typed (it
// decides what an address may be); what comes back is the source, which the list shows queued and then moves on by its
// own poll. A refusal is said in a line that takes the focus, nothing is added to the list, and what was typed stays.
// A host is plain text in a direction of its own, never markup or a link.
const MAX_PAGES = 20;

export type Message =
  | { kind: "busy" }
  // `restarted`: the address was a failed or stuck reading, and it was started anew (not "carried on").
  | {
      kind: "added";
      id: string;
      host: string;
      duplicate: boolean;
      again: boolean;
      restarted: boolean;
    }
  | { kind: "refused"; reason: WebsiteRefusal };

// The host is one unit: it moves whole to the next line (never split at its hyphen, so that the sentence's full stop
// is not left at the start of a line), and only a host longer than the line itself is broken (T207 review U1).
const host = (text: React.ReactNode) => (
  <bdi className="inline-block max-w-full font-medium wrap-anywhere">{text}</bdi>
);

// What asking for a website came to, in words.
export function WebsiteSaid({ message }: { message: Message }) {
  const t = useTranslations("Website");
  if (message.kind === "busy") return t("sending");
  if (message.kind === "refused")
    return t(`refusal.${message.reason}`, { count: DAILY_UPLOAD_CAP });
  const key = message.restarted
    ? "restarted"
    : message.duplicate
      ? message.again
        ? "again"
        : "duplicate"
      : "added";
  return t.rich(key, { host: message.host, site: host });
}

export function WebsiteForm({
  businessId,
  prefill,
  sources,
  onAdded,
}: {
  businessId: string;
  // The Brain's website, when it plainly is an address (`prefillAddress`).
  prefill: string;
  // The list now, to tell "read again" from "already being read".
  sources: SourceView[];
  onAdded: (source: SourceView) => void;
}) {
  const t = useTranslations("Website");
  const locale = useLocale();
  const id = useId();
  const [address, setAddress] = useState(prefill);
  const [message, setMessage] = useState<Message | null>(null);
  const alert = useRef<HTMLParagraphElement>(null);
  const busy = message?.kind === "busy";
  const refused = message?.kind === "refused";
  // "Added, reading starts" is said while that reading goes on; once its row is done, failed or stuck the row says the
  // rest, and the line goes (T207 review U3).
  const over = message?.kind === "added" && readingOver(message.id, sources);
  const shown = over ? null : message;

  // A refusal takes the focus, so a person who used the keyboard hears it, and the field is described by it.
  useEffect(() => {
    if (refused) alert.current?.focus();
  }, [refused, message]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (address.trim() === "") {
      setMessage({ kind: "refused", reason: "required" });
      return;
    }
    setMessage({ kind: "busy" });
    const data = new FormData();
    data.set("locale", locale);
    data.set("business", businessId);
    data.set("address", address);
    const result = await addWebsiteAction(data).catch(() => null);
    if (result === null || result.status === "refused") {
      setMessage({ kind: "refused", reason: refusalOfWebsite(result?.code ?? null) });
      return;
    }
    const before = sources.find(({ id: other }) => other === result.source.id);
    onAdded(result.source);
    setMessage({
      kind: "added",
      id: result.source.id,
      host: result.source.name,
      ...addedAs(before, result),
    });
  }

  return (
    <Card className="flex flex-col gap-3">
      <h2 id={`${id}-title`} className="text-h3">
        {t("title")}
      </h2>
      <p className="text-sm text-muted-foreground">{t("hint", { pages: MAX_PAGES })}</p>
      <form
        onSubmit={submit}
        noValidate
        className="flex flex-col gap-3"
        aria-labelledby={`${id}-title`}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-address`}>{t("label")}</Label>
          <div className="flex flex-wrap items-start gap-2">
            <Input
              id={`${id}-address`}
              name="address"
              type="text"
              inputMode="url"
              autoComplete="url"
              autoCapitalize="none"
              spellCheck={false}
              dir="ltr"
              placeholder={t("placeholder")}
              value={address}
              onChange={(event) => setAddress(event.target.value)}
              aria-invalid={refused ? true : undefined}
              aria-describedby={refused ? `${id}-problem` : `${id}-help`}
              className="min-w-0 flex-[1_1_16rem] text-start"
            />
            <Button
              type="submit"
              variant="secondary"
              aria-disabled={busy}
              className={cn(busy && "opacity-50")}
            >
              {busy ? t("sending") : t("submit")}
            </Button>
          </div>
          <p id={`${id}-help`} className="text-small text-muted-foreground">
            {t.rich("help", { addr: (text) => <bdi dir="ltr">{text}</bdi> })}
          </p>
        </div>
        {refused ? (
          <p
            ref={alert}
            id={`${id}-problem`}
            role="alert"
            tabIndex={-1}
            className="text-small text-destructive wrap-anywhere"
          >
            <WebsiteSaid message={message} />
          </p>
        ) : (
          <p role="status" className="text-small text-muted-foreground wrap-anywhere">
            {shown !== null && <WebsiteSaid message={shown} />}
          </p>
        )}
      </form>
    </Card>
  );
}
