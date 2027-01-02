"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Alert, Button, ConfirmDialog, PageHeader } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { isDefault, type Rules, type Service, type Template } from "../business/diary-settings";
import type { Applied } from "../business/diary-settings-actions";
import { TemplateCards, useTemplateText } from "./diary-settings-cards";
import { RulesForm } from "./diary-settings-form";
import { TemplateReview } from "./diary-settings-review";
import { useRuleText } from "./diary-settings-text";
import { WaitlistSwitch } from "./diary-waitlist-switch";

// "הגדרת התורים" (T350): with no template chosen and no rule changed, the ready templates and a way to start without
// one; after that the form of every rule. Picking a template shows its review first. An operator and a viewer read the
// form and nothing else.

// What a confirmed template did, and what it did not.
export function AppliedNote({ applied }: { applied: Applied }) {
  const t = useTranslations("Diary.setup.applied");
  const rules = useTranslations("Diary.setup.rules");
  const length = useTranslations("Diary.treatments");
  const template = useTemplateText();
  const ruleText = useRuleText();
  const partly = applied.failed.length > 0;
  return (
    <Alert
      tone={partly ? "warning" : "success"}
      title={t(partly ? "partly" : "title")}
      data-applied={partly ? "partly" : "all"}
    >
      <div className="flex flex-col gap-2 wrap-anywhere">
        <p>{t("template", { name: template(applied.template).name })}</p>
        {applied.changes.length === 0 ? (
          <p>{t("rulesSame")}</p>
        ) : (
          <div>
            <p className="font-medium">{t("rules")}</p>
            <ul className="list-disc ps-5">
              {applied.changes.map(({ key, to }) => (
                <li key={key}>
                  {rules(key)}: {ruleText(key, to)}
                </li>
              ))}
            </ul>
          </div>
        )}
        {applied.saved.length > 0 && (
          <div data-lengths="saved">
            <p className="font-medium">{t("lengths")}</p>
            <ul className="list-disc ps-5">
              {applied.saved.map(({ name, minutes }, i) => (
                <li key={i}>
                  <bdi>{name}</bdi> · {length("minutes", { count: minutes })}
                </li>
              ))}
            </ul>
          </div>
        )}
        {partly && (
          <div data-lengths="failed">
            <p className="font-medium">{t("failed")}</p>
            <ul className="list-disc ps-5">
              {applied.failed.map(({ name, why }, i) => (
                <li key={i}>
                  <bdi>{name}</bdi>. {t(`why.${why}`)}
                </li>
              ))}
            </ul>
            {/* A treatment that was deleted cannot be picked again. */}
            {applied.failed.some(({ why }) => why !== "gone") && <p>{t("retry")}</p>}
          </div>
        )}
        {applied.skipped.length > 0 && (
          <div data-lengths="skipped">
            <p className="font-medium">{t("skipped")}</p>
            <ul className="list-disc ps-5">
              {applied.skipped.map((name, i) => (
                <li key={i}>
                  <bdi>{name}</bdi>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Alert>
  );
}

export function DiarySettingsScreen({
  businessId,
  manage,
  category,
  settings,
  waitlist = null,
  templates,
  defaults,
  services,
}: {
  businessId: string;
  // The owner or an administrator.
  manage: boolean;
  category: BusinessView["category"];
  settings: Rules;
  // Whether the waiting list is on (T394); null on Google, where there is none.
  waitlist?: boolean | null;
  templates: Template[];
  defaults: Rules;
  services: Service[];
}) {
  const t = useTranslations("Diary.setup");
  const text = useTemplateText();
  // "home" is the cards or the form, by what is stored.
  const [view, setView] = useState<"home" | "cards" | { template: Template }>("home");
  const [without, setWithout] = useState(false);
  const [applied, setApplied] = useState<Applied | null>(null);
  // What the form holds and has not saved: leaving it for the cards asks first.
  const [unsaved, setUnsaved] = useState(false);
  const [asking, setAsking] = useState(false);
  // The focus goes to the title after each move between the views, not when the page is first drawn.
  const [moves, setMoves] = useState(0);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (moves > 0) title.current?.focus();
  }, [moves]);

  const go = (next: typeof view) => {
    setView(next);
    setApplied(null);
    setMoves((count) => count + 1);
  };

  const fresh = manage && !without && settings.template === null && isDefault(settings, defaults);
  const review = typeof view === "object" ? view.template : null;
  const cards = view === "cards" || (view === "home" && fresh);
  const heading = review
    ? t("review.title", { name: text(review.id).name })
    : cards
      ? t("cards.title")
      : t("title");
  const lead = review
    ? t("review.lead")
    : cards
      ? t("cards.lead")
      : settings.template === null
        ? t("form.noTemplate")
        : t("form.byTemplate", { name: text(settings.template).name });
  const action =
    !manage || review ? undefined : cards ? (
      // The keys keep these two apart: the dialog gives the focus back to the button that opened it, and this one
      // must not be that button.
      <Button
        key="back"
        type="button"
        variant="secondary"
        onClick={() => {
          setWithout(true);
          go("home");
        }}
      >
        {t(fresh ? "cards.without" : "cards.back")}
      </Button>
    ) : (
      <Button
        key="change"
        type="button"
        variant="secondary"
        onClick={() => (unsaved ? setAsking(true) : go("cards"))}
      >
        {t(settings.template === null ? "form.choose" : "form.change")}
      </Button>
    );

  const waitlistCard = waitlist !== null && (
    <WaitlistSwitch businessId={businessId} manage={manage} on={waitlist} />
  );

  return (
    <main className="flex flex-col gap-4">
      <PageHeader
        title={heading}
        description={lead}
        actions={action}
        titleProps={{ ref: title, tabIndex: -1 }}
      />
      {!manage && (
        <p className="text-small text-muted-foreground" data-read-only>
          {t("readOnly")}
        </p>
      )}
      {/* In the page before it is filled, so a screen reader says what was saved. */}
      <div role="status" className={applied ? undefined : "sr-only"}>
        {applied && <AppliedNote applied={applied} />}
      </div>
      {review ? (
        <TemplateReview
          businessId={businessId}
          template={review}
          settings={settings}
          templates={templates}
          defaults={defaults}
          services={services}
          onBack={() => go("home")}
          onApplied={(result) => {
            setView("home");
            setApplied(result);
            setMoves((count) => count + 1);
          }}
        />
      ) : cards ? (
        <>
          <TemplateCards
            templates={templates}
            category={category}
            current={settings.template}
            onChoose={(template) => go({ template })}
          />
          {/* Before anything was chosen these cards are the page, and the list does not wait for a template. */}
          {fresh && waitlistCard}
        </>
      ) : (
        <>
          {waitlistCard}
          <RulesForm
            businessId={businessId}
            manage={manage}
            settings={settings}
            service={services[0]?.name ?? null}
            onUnsaved={setUnsaved}
          />
        </>
      )}
      {manage && (
        <ConfirmDialog
          open={asking}
          onCancel={() => setAsking(false)}
          onConfirm={() => {
            setAsking(false);
            go("cards");
          }}
          title={t("form.leave.title")}
          description={t("form.leave.text")}
          confirmLabel={t("form.leave.confirm")}
          cancelLabel={t("form.leave.cancel")}
          focusCancel
        />
      )}
    </main>
  );
}
