"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Badge,
  Button,
  buttonVariants,
  Card,
  ChevronDownIcon,
  cn,
  EmptyState,
} from "@aibos/ui";
import { detailsPath } from "../business/sections";
import { getPathname, Link } from "../i18n/navigation";
import { addWebsiteAction, readSourcesAction } from "../sources/actions";
import { ACCEPT, DAILY_UPLOAD_CAP, LIMIT_VALUES } from "../sources/limits";
import { finishedPath, uploadsPath } from "../sources/paths";
import { listForm, signedOutMidway, uploader, type Upload } from "../sources/upload";
import { watchSources } from "../sources/watch";
import {
  canReadAgain,
  failureOf,
  heardOf,
  isPending,
  isToday,
  isWebsite,
  notAdded,
  readingFailure,
  readingOver,
  refusalOfUpload,
  refusalOfWebsite,
  typeOf,
  websiteFailureOf,
  withSource,
  withUploaded,
  type FailureWords,
  type SourceView,
  type WebsiteRefusal,
} from "../sources/view";
import { StatusPill } from "./status-pill";
import { WebsiteForm } from "./website-form";

// The documents and websites of a business (T206, T207, T378): the button that uploads a document, the form that has a website
// read, and the list with what reading each found. It is the
// same on "מוח עסקי" (the "מקורות" tab) and in the setup's sources step. The list is one card with a hairline
// between its rows (design system §14), not a card per row. The file goes from the browser straight to storage
// (`sources/upload.ts`, which keeps it going when this screen is left); the list is read again every 2 seconds while a
// document is being uploaded, queued or read. Every name is a file name: plain text in a direction of its own, never
// markup or a link.
const TONE = {
  uploading: "neutral",
  queued: "neutral",
  reading: "warning",
  done: "approved",
  failed: "danger",
  stalled: "danger",
} as const;

function form(locale: string, businessId: string): FormData {
  const data = new FormData();
  data.set("locale", locale);
  data.set("business", businessId);
  return data;
}

// The file's name, for a sentence: isolated, so a Latin name or a mark in it cannot reorder the line around it.
// One unit: a host moves whole to the next line (never split at its hyphen, which would start a line with the full stop
// of the sentence); only a name longer than the line is broken (T207 review U1).
const nameOf = (text: React.ReactNode) => (
  <bdi className="inline-block max-w-full font-medium wrap-anywhere">{text}</bdi>
);

// The name inside an upload's sentence is not a unit: a file name longer than the line, boxed, takes whole lines and
// leaves the "…" after it alone on the next one (T378). It flows with the words; one too long for a phone's line also
// fills the line it starts on, or its last letters would stand alone under it.
const LONG_NAME = 24;
const flowing = (name: string) =>
  function Name(text: React.ReactNode) {
    return (
      <bdi className={cn("font-medium", name.length > LONG_NAME ? "break-all" : "wrap-anywhere")}>
        {text}
      </bdi>
    );
  };

// What pressing "read again" on a row came to: it is going out, or it was refused (nothing was started).
export type Again =
  { id: string; busy: true } | { id: string; busy: false; reason: WebsiteRefusal };

export function SourceRow({
  source,
  reviewHref,
  timeZone,
  onReadAgain,
  again = null,
}: {
  source: SourceView;
  reviewHref: string;
  timeZone: string;
  // Owner and administrator: reads a failed or stuck website again from its stored address.
  onReadAgain?: (source: SourceView) => void;
  again?: Again | null;
}) {
  const t = useTranslations("Documents");
  const w = useTranslations("Website");
  const format = useFormatter();
  const website = isWebsite(source);
  const type = typeOf(source.file_type);
  const lines: React.ReactNode[] = [];
  if (source.status === "done") {
    lines.push(
      source.suggested_count > 0 ? (
        <span key="new" className="text-foreground">
          {t("found.new", { count: source.suggested_count })}
        </span>
      ) : (
        t(website ? "found.nothingOnSite" : "found.nothing")
      ),
    );
    if (source.known_count > 0) lines.push(t("found.known", { count: source.known_count }));
    for (const { reason, count } of notAdded(source)) {
      lines.push(
        t(website && reason === "dropped" ? "found.droppedOnSite" : `found.${reason}`, { count }),
      );
    }
    if (source.pages_without_text > 0) {
      lines.push(t("found.withoutText", { count: source.pages_without_text }));
    }
    if (website && source.pages_not_read > 0) {
      lines.push(w("notRead", { count: source.pages_not_read }));
    }
  } else if (source.status === "failed") {
    lines.push(
      website
        ? w(`failure.${websiteFailureOf(source.failure_code)}`)
        : t(failureOf(source.failure_code), LIMIT_VALUES),
    );
  } else if (source.status === "stalled") {
    lines.push(website ? w("stalled") : t("stalled"));
  } else if (source.status === "uploading") {
    lines.push(t("notFinished")); // a file's only: a website is never uploaded
  } else {
    lines.push(website ? w(source.status) : t(source.status));
  }
  const read =
    website && source.status === "done" && source.finished_at !== null
      ? isToday(source.finished_at, new Date(), timeZone)
        ? w("readToday")
        : w("readOn", {
            date: format.dateTime(new Date(source.finished_at), { dateStyle: "long", timeZone }),
          })
      : null;
  return (
    <li className="flex flex-col gap-2 px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <p className="text-sm">{nameOf(source.name)}</p>
          <p className="text-small text-muted-foreground">
            {website && w("type")}
            {!website && type !== null && <bdi dir="ltr">{t(`types.${type}`)}</bdi>}
            {/* A file not yet read, or refused, has no pages to count (T378). */}
            {source.pages > 0 && (
              <>
                {(website || type !== null) && " · "}
                {t("pages", { count: source.pages })}
              </>
            )}
            {read !== null && ` · ${read}`}
          </p>
        </div>
        <StatusPill tone={TONE[source.status]}>{t(`status.${source.status}`)}</StatusPill>
      </div>
      <ul className="flex flex-col gap-0.5 text-small text-muted-foreground">
        {lines.map((line, index) => (
          <li key={index}>{line}</li>
        ))}
      </ul>
      {source.status === "done" && source.suggested_count > 0 && (
        <Link
          href={reviewHref}
          className={cn(buttonVariants({ variant: "secondary" }), "self-start")}
        >
          {t("found.review")}
        </Link>
      )}
      {onReadAgain !== undefined && canReadAgain(source) && (
        <>
          <Button
            type="button"
            variant="secondary"
            aria-disabled={again?.busy === true}
            className={cn("self-start", again?.busy === true && "opacity-50")}
            onClick={() => {
              if (again?.busy !== true) onReadAgain(source);
            }}
          >
            {again?.busy === true ? w("sending") : w("readAgain")}
          </Button>
          {again !== null && !again.busy && (
            <p role="alert" className="text-small text-destructive wrap-anywhere">
              {w(`refusal.${again.reason}`, { count: DAILY_UPLOAD_CAP })}
            </p>
          )}
        </>
      )}
    </li>
  );
}

// A page, for the empty list (decorative: the empty state's tile hides it from a screen reader).
function FileIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
      <path d="M14 3v5h5M9 13h6M9 17h4" />
    </svg>
  );
}

// The upload of this tab, in words (T378): how far it got, why it was refused or stopped, and the way to try again.
// A screen reader hears it through two live regions that are always here: the first says the file's name when it
// starts and when it is done, the second says each quarter passed, so the moving percentage is never read out.
// A refusal or a stop is an alert that the caller may focus. The file's name is in a direction of its own (a rich tag
// `file`, and the value `name` it holds: they must not share a key). Signed out, the way back in opens in a new tab: the
// file waits in this one. A file the reading then refused keeps its reason here (`failure`), as an alert too.
export function UploadStatus({
  upload,
  over,
  failure = null,
  signInHref,
  onRetry,
  alertRef,
}: {
  upload: Upload | null;
  // The uploaded source is done, failed or stuck in the list: the row says the rest, and the line goes.
  over: boolean;
  failure?: FailureWords | null;
  signInHref: string;
  onRetry: () => void;
  alertRef?: React.Ref<HTMLParagraphElement>;
}) {
  const t = useTranslations("Documents");
  const named = (key: "uploading" | "uploaded", name: string) =>
    t.rich(key, { name, file: flowing(name) });
  const sending = upload?.phase === "sending" ? upload : null;
  const quarter = sending === null ? 0 : Math.floor(sending.percent / 25) * 25;
  const problem =
    upload?.phase === "done" && failure !== null ? (
      <>
        <span className="block">{flowing(upload.name)(upload.name)}</span>
        {t(failure, LIMIT_VALUES)}
      </>
    ) : upload?.phase === "refused" ? (
      t(`refusal.${refusalOfUpload(upload.code)}`, LIMIT_VALUES)
    ) : upload?.phase !== "interrupted" ? null : upload.why === "unavailable" ? (
      t("refusal.unavailable")
    ) : (
      t.rich(`interrupted.${upload.why}`, {
        name: upload.name,
        file: flowing(upload.name),
        link: (text) => (
          <a
            href={signInHref}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium underline underline-offset-4"
          >
            {text}
          </a>
        ),
      })
    );
  // Only "finished" is left to send: the button does not say the file goes up again.
  const stored =
    upload?.phase === "interrupted" && (upload.why === "unstarted" || upload.why === "signedOut");
  return (
    <>
      <p role="status" className="text-small text-muted-foreground wrap-anywhere">
        {sending !== null
          ? named("uploading", sending.name)
          : upload?.phase === "done" && !over
            ? named("uploaded", upload.name)
            : null}
      </p>
      {sending !== null && (
        <div className="flex items-center gap-3">
          <div
            role="progressbar"
            aria-label={t("progressLabel", { name: sending.name })}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={sending.percent}
            className="h-1.5 flex-1 overflow-hidden rounded-sm bg-muted"
          >
            <div className="h-full rounded-sm bg-brand" style={{ width: `${sending.percent}%` }} />
          </div>
          <bdi dir="ltr" className="text-small text-muted-foreground tabular-nums">
            {`${sending.percent}%`}
          </bdi>
        </div>
      )}
      <div role="status" className="sr-only">
        {quarter > 0 && quarter < 100 ? t("progressSaid", { percent: quarter }) : ""}
      </div>
      {problem !== null && (
        <p
          ref={alertRef}
          role="alert"
          tabIndex={-1}
          className="text-small text-destructive wrap-anywhere"
        >
          {problem}
        </p>
      )}
      {upload?.phase === "interrupted" && (
        <Button type="button" variant="secondary" className="self-start" onClick={onRetry}>
          {t(stored ? "retry" : "tryUpload")}
        </Button>
      )}
    </>
  );
}

export function SourcesPanel({
  businessId,
  initial,
  uploads,
  refresh = false,
  timeZone,
  website = "",
  onChange,
  foldList = false,
  keepsRefusal = false,
}: {
  businessId: string;
  // The list as the server read it; null when it could not be read.
  initial: SourceView[] | null;
  // Owner and administrator upload; the others see the list. The API decides.
  uploads: boolean;
  // Read the list once more when it appears: the step it is in can be reached after the page was drawn.
  refresh?: boolean;
  // The business's time zone, for "נקרא היום" on a website.
  timeZone: string;
  // The Brain's website when it plainly is an address (`prefillAddress`): where the form starts.
  website?: string;
  // Told every time the list changes, so the setup chat can say what a reading found (T207).
  onChange?: (sources: SourceView[]) => void;
  // Fold the list, closed, under its title and count (T221: the setup's sources step, where the chat says what each
  // reading found; on a phone the rows would push the chat ~1,600 px down). What the rows do is the same inside.
  foldList?: boolean;
  // The screen around this list shows a refusal too, and forgets it itself (the setup's other steps, T378).
  keepsRefusal?: boolean;
}) {
  const t = useTranslations("Documents");
  const w = useTranslations("Website");
  const locale = useLocale();
  const [sources, setSources] = useState<SourceView[] | null>(initial);
  const [again, setAgain] = useState<Again | null>(null);
  // The upload of this business in this tab, kept outside the screen: it is still there after a move between pages.
  const upload = useSyncExternalStore(
    uploader.subscribe,
    () => uploader.get(businessId),
    () => null,
  );
  const [announce, setAnnounce] = useState("");
  // The last poll did not come back: the list may be out of date, and it says so (it asks again by itself).
  const [pollFailed, setPollFailed] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const pick = useRef<HTMLButtonElement>(null);
  const alert = useRef<HTMLParagraphElement>(null);
  const busy = upload?.phase === "sending";
  // Also while a file is being sent: a list read before the upload started must not lose its row for good.
  const polling = !signedOutMidway(upload) && (busy || (sources ?? []).some(isPending));
  const reviewHref = detailsPath(businessId);
  const signInHref = getPathname({
    href: { pathname: "/sign-in", query: { next: detailsPath(businessId) } },
    locale,
  });

  // A refusal or a stop takes the focus, so a person who used the keyboard hears it. One that was already there when
  // this screen was opened does not: the person is doing something else by now.
  const seen = useRef(upload);
  useEffect(() => {
    if (seen.current === upload) return;
    seen.current = upload;
    if (upload?.phase === "refused" || upload?.phase === "interrupted") alert.current?.focus();
  }, [upload]);
  // What the reading of this tab's upload refused, if it did.
  const failure = upload?.phase === "done" ? readingFailure(upload.source.id, sources ?? []) : null;
  const saidFailed = useRef<string | undefined>(undefined);
  useEffect(() => {
    saidFailed.current = failure !== null ? upload?.source?.id : undefined;
  });
  // A refusal is over once the screen that showed it is left.
  useEffect(
    () => () => {
      if (!keepsRefusal || saidFailed.current !== undefined) {
        uploader.dismiss(businessId, saidFailed.current);
      }
    },
    [businessId, keepsRefusal],
  );

  // The row of the upload, as soon as the server made it and again once it is queued (state taken in the render that
  // sees it, as the setup screen does with its announcements).
  const sent = upload?.source ?? null;
  const [taken, setTaken] = useState<SourceView | null>(null);
  if (taken !== sent) {
    setTaken(sent);
    if (sent !== null) setSources((list) => withUploaded(list ?? [], sent));
  }

  // While a document is being uploaded, queued or read, ask again every 2 seconds. One that moves to done or failed is
  // said once to a screen reader.
  const known = useRef<SourceView[] | null>(sources);
  useEffect(() => {
    known.current = sources;
    if (sources !== null) onChange?.(sources);
    // `onChange` is the parent's setter: the list changing is what it is told.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sources]);
  useEffect(() => {
    if (!polling) return;
    return watchSources({
      read: async () => {
        const read = listForm(locale, businessId, uploader.get(businessId));
        const result = await readSourcesAction(read).catch(() => null);
        return result !== null && result.status === "ok" ? result.sources : null;
      },
      known: () => known.current,
      onUnread: () => setPollFailed(true),
      onRead: () => setPollFailed(false),
      onEnded: (now) => {
        const heard = heardOf(now);
        setAnnounce(
          heard === "stalledWebsite"
            ? w("announce.stalled", { name: now.name })
            : t(`announce.${heard}`, { name: now.name }),
        );
      },
      onSources: setSources,
    });
  }, [polling, locale, businessId, t, w]);

  useEffect(() => {
    if (!refresh) return;
    let current = true;
    void readSourcesAction(listForm(locale, businessId, uploader.get(businessId)))
      .then((result) => {
        if (current && result.status === "ok") setSources(result.sources);
      })
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [refresh, locale, businessId]);

  async function retry() {
    const read = listForm(locale, businessId, uploader.get(businessId));
    const result = await readSourcesAction(read).catch(() => null);
    setPollFailed(result === null || result.status !== "ok");
    if (result !== null && result.status === "ok") setSources(result.sources);
  }

  // A failed or stuck website is read again from the address it was given: a new reading of the same row.
  async function readAgain(source: SourceView) {
    if (again?.busy === true || source.address === null) return;
    setAgain({ id: source.id, busy: true });
    const data = form(locale, businessId);
    data.set("address", source.address);
    const result = await addWebsiteAction(data).catch(() => null);
    if (result === null || result.status === "refused") {
      setAgain({
        id: source.id,
        busy: false,
        reason: refusalOfWebsite(result?.code ?? null),
      });
      return;
    }
    setAgain(null);
    setSources((list) => withSource(list ?? [], result.source));
    setAnnounce(w("readingAgain", { name: result.source.name }));
  }

  function onPick(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // the same file can be chosen again
    if (file === undefined) return;
    uploader.start(businessId, file, {
      start: getPathname({ href: uploadsPath(businessId), locale }),
      finished: (sourceId) => getPathname({ href: finishedPath(businessId, sourceId), locale }),
    });
  }

  function tryAgain() {
    uploader.retry(businessId);
    pick.current?.focus(); // the button that was pressed is gone
  }

  const rows = (sources ?? []).map((source) => (
    <SourceRow
      key={source.id}
      source={source}
      reviewHref={reviewHref}
      timeZone={timeZone}
      onReadAgain={uploads ? readAgain : undefined}
      again={again?.id === source.id ? again : null}
    />
  ));

  return (
    <section aria-labelledby="documents-title" className="flex flex-col gap-4">
      <Card className="flex flex-col gap-3">
        <h2 id="documents-title" className="text-h3">
          {t("title")}
        </h2>
        <p className="text-sm text-muted-foreground">
          {uploads ? t("hint", LIMIT_VALUES) : t("hintReadOnly")}
        </p>
        {uploads && (
          <div className="flex flex-col items-start gap-2">
            <input
              ref={input}
              type="file"
              accept={ACCEPT}
              tabIndex={-1}
              aria-hidden="true"
              className="sr-only"
              onChange={onPick}
            />
            <Button
              ref={pick}
              type="button"
              variant="secondary"
              aria-disabled={busy}
              className={cn(busy && "opacity-50")}
              onClick={() => {
                if (!busy) input.current?.click();
              }}
            >
              {t("upload")}
            </Button>
          </div>
        )}
        <UploadStatus
          upload={upload}
          over={upload?.phase === "done" && readingOver(upload.source.id, sources ?? [])}
          failure={failure}
          signInHref={signInHref}
          onRetry={tryAgain}
          alertRef={alert}
        />
      </Card>
      {uploads && (
        <WebsiteForm
          businessId={businessId}
          prefill={website}
          sources={sources ?? []}
          onAdded={(source) => setSources((list) => withSource(list ?? [], source))}
        />
      )}
      <div role="status" className="sr-only">
        {announce}
      </div>
      {/* Stopped by the sign-in, the upload's card says why, and has the one button to press. */}
      {pollFailed && sources !== null && !signedOutMidway(upload) && (
        <Alert
          tone="warning"
          actions={
            <Button type="button" variant="secondary" onClick={retry}>
              {t("retry")}
            </Button>
          }
        >
          <p role="alert">{t("pollFailed")}</p>
        </Alert>
      )}
      {sources === null ? (
        <Alert
          tone="danger"
          actions={
            <Button type="button" variant="secondary" onClick={retry}>
              {t("retry")}
            </Button>
          }
        >
          <p>{t("listError")}</p>
        </Alert>
      ) : sources.length === 0 ? (
        <Card className="p-0">
          <EmptyState icon={<FileIcon />} title={t("empty")} titleAs="p" />
        </Card>
      ) : foldList ? (
        <details className="group/list rounded-xl border bg-card shadow-xs">
          <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-xl px-5 py-3 [&::-webkit-details-marker]:hidden">
            <span className="text-h3">{t("listTitle")}</span>
            <Badge tone="neutral" className="min-w-5.5 justify-center rounded-full tabular-nums">
              <bdi dir="ltr">{sources.length}</bdi>
            </Badge>
            <ChevronDownIcon className="ms-auto shrink-0 text-muted-foreground group-open/list:rotate-180" />
          </summary>
          <ul aria-label={t("listLabel")} className="flex flex-col divide-y border-t">
            {rows}
          </ul>
        </details>
      ) : (
        <div className="flex flex-col gap-2">
          <h2 className="text-h3">{t("listTitle")}</h2>
          <ul
            aria-label={t("listLabel")}
            className="flex flex-col divide-y rounded-xl border bg-card shadow-xs"
          >
            {rows}
          </ul>
        </div>
      )}
    </section>
  );
}
