import { useTranslations } from "next-intl";
import { Badge, Card } from "@aibos/ui";
import type { LiveVersion } from "../api/brain";
import type { BrainChange } from "../api/proposals";
import {
  groupId,
  groupOf,
  hasTypedHandoff,
  hintsOf,
  profileOf,
  savedAfterPublish,
  type SavedPreferences,
} from "../business/receptionist-profile";
import type { Configuration } from "../business/receptionist-configuration";
import { useLanguageNames } from "./language-names";

const LINK =
  "inline-flex min-h-11 items-center font-medium text-brand underline underline-offset-4 hover:text-brand-hover";

// The head of the receptionist's screen (T226): what kind of receptionist the owner has, from what is SAVED, by code
// (`business/receptionist-profile.ts`): the tone as the headline, one line, compact labels, what is not filled in
// (each a link to its group), and the hints the values point at. Under it, which version customers hear and that a
// save reaches them at the next publish. It never calls the saved profile published. A role that may not edit sees
// the profile and the status, and no hint that asks it to change something.
export function ReceptionistProfile({
  saved,
  configuration = null,
  live,
  changes,
  edits,
}: {
  saved: SavedPreferences;
  // The typed rules count with the words of the handoff field: either says when she hands over.
  configuration?: Configuration | null;
  live: LiveVersion | null;
  // The saves that were not undone; null when the review could not be read (then nothing is said of a save after).
  changes: readonly BrainChange[] | null;
  edits: boolean;
}) {
  const t = useTranslations("Receptionist");
  const names = useLanguageNames();
  const typedHandoff = hasTypedHandoff(configuration);
  const profile = profileOf(saved, typedHandoff);
  const hints = edits ? hintsOf(saved, typedHandoff) : [];
  const spoken = ["he", ...(profile.english ? ["en"] : []), ...profile.others];
  const line = [
    profile.replyLength && t(`profile.line.length.${profile.replyLength}`),
    t("profile.line.languages", { names: names(spoken) }),
    t(profile.handoffSet ? "profile.line.handoff" : "profile.line.noHandoff"),
  ].filter(Boolean);
  const after = savedAfterPublish(changes, live);
  return (
    <Card
      role="region"
      aria-labelledby="receptionist-profile-title"
      className="flex flex-col gap-4"
    >
      <div className="flex flex-col gap-1.5">
        <p className="flex flex-wrap items-center gap-2 text-small text-muted-foreground">
          <span id="receptionist-profile-title">{t("profile.title")}</span>
          <Badge>{t("profile.saved")}</Badge>
        </p>
        {profile.empty ? (
          <>
            <h2 className="text-h2">
              {t(edits ? "profile.emptyTitle" : "profile.emptyTitleReadOnly")}
            </h2>
            <p className="max-w-prose text-sm text-muted-foreground">
              {t(edits ? "profile.emptyText" : "profile.emptyTextReadOnly")}
            </p>
          </>
        ) : (
          <>
            <h2 className="text-h2 wrap-anywhere">
              {profile.tone === null ? (
                <span className="text-muted-foreground">{t("profile.noTone")}</span>
              ) : (
                <bdi>{profile.tone}</bdi>
              )}
            </h2>
            <p className="max-w-prose text-sm text-muted-foreground">{line.join(" ")}</p>
          </>
        )}
      </div>
      {!profile.empty && (
        <ul className="flex flex-wrap gap-2">
          {profile.replyLength && (
            <li>
              <Badge tone="brand">{t(`lengths.${profile.replyLength}`)}</Badge>
            </li>
          )}
          {spoken.map((code, at) => (
            <li key={code}>
              <Badge tone="brand">
                {at === 0
                  ? t("languages.hebrew")
                  : code === "en"
                    ? t("languages.english")
                    : names([code])}
              </Badge>
            </li>
          ))}
          <li>
            <Badge tone={profile.handoffSet ? "brand" : "neutral"}>
              {t(profile.handoffSet ? "profile.handoffSet" : "profile.handoffNotSet")}
            </Badge>
          </li>
        </ul>
      )}
      {profile.missing.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-small">
          <Badge tone="warning">{t("profile.incomplete")}</Badge>
          <span className="text-muted-foreground">{t("profile.missing")}</span>
          <ul className="flex flex-wrap gap-x-4">
            {profile.missing.map((field) => (
              <li key={field}>
                <a href={`#${groupId(groupOf(field))}`} className={LINK}>
                  {t(`fields.${field}`)}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      {hints.length > 0 && (
        <div className="flex flex-col gap-1 border-t pt-4">
          <h3 className="text-sm font-medium">{t("profile.hintsTitle")}</h3>
          <ul className="flex flex-col gap-1">
            {hints.map(({ hint, group }) => (
              <li key={hint} className="flex flex-wrap items-center gap-x-3 text-sm">
                <span className="max-w-prose">{t(`profile.hints.${hint}`)}</span>
                <a href={`#${groupId(group)}`} className={LINK}>
                  {t(`groups.${group}.title`)}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-col gap-2 border-t pt-4 text-sm">
        <p>
          {live === null
            ? t("status.never")
            : t(edits ? "status.live" : "status.liveReadOnly", { version: live.version })}
        </p>
        {after && live !== null && (
          <p className="font-medium">{t("status.savedAfter", { version: live.version })}</p>
        )}
      </div>
    </Card>
  );
}
