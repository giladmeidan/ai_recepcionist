"use client";

import { useTranslations } from "next-intl";
import { Badge, Button, Card, CheckIcon, cn } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import type { Template } from "../business/diary-settings";
import { useSpan } from "./diary-settings-text";

// The ready templates, one card each (T350). What a card says is read from the template's own rules; the business's
// category is only compared with `suits`, to mark the card that fits.

export type TemplateId = "hair_salon" | "barbershop" | "nail_studio" | "cosmetics";

// The name and the line of a template. A template with no words here shows its id.
export function useTemplateText() {
  const t = useTranslations("Diary.setup.templates");
  return (id: string) => {
    const known = t.has(`${id as TemplateId}.name`);
    return {
      name: known ? t(`${id as TemplateId}.name`) : id,
      lead: known ? t(`${id as TemplateId}.lead`) : "",
    };
  };
}

export function TemplateCards({
  templates,
  category,
  current,
  onChoose,
}: {
  templates: Template[];
  category: BusinessView["category"];
  // The template chosen before, if any.
  current: string | null;
  onChoose: (template: Template) => void;
}) {
  const t = useTranslations("Diary.setup.cards");
  const span = useSpan();
  const text = useTemplateText();

  return (
    <>
      <ul className="grid gap-4 lg:grid-cols-2">
        {templates.map((template) => {
          const { name, lead } = text(template.id);
          const fits = template.suits.includes(category);
          const { rules } = template;
          const lines = [
            t("treatments", { count: template.treatments.length }),
            t(rules.customer_picks_staff ? "picks" : "noPick"),
            ...(rules.gap_minutes ? [t("gap", { span: span(rules.gap_minutes) })] : []),
            rules.questions?.[0]
              ? t.rich("question", { question: () => <bdi>{rules.questions![0]}</bdi> })
              : t("noQuestions"),
            ...(rules.approval === "first_visit" ? [t("firstVisit")] : []),
            ...(rules.approval === "always" ? [t("always")] : []),
            t("cancel", { span: span(rules.cancel_until_minutes ?? 0) }),
          ];
          return (
            <li key={template.id} className="flex min-w-0" data-template={template.id}>
              <Card className={cn("flex w-full flex-col gap-4", fits && "border-primary")}>
                <div className="flex flex-col gap-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-h2 text-foreground">{name}</h2>
                    {fits && <Badge tone="brand">{t("fits")}</Badge>}
                    {template.id === current && <Badge tone="neutral">{t("current")}</Badge>}
                  </div>
                  <p className="text-sm text-muted-foreground">{lead}</p>
                </div>
                <ul className="flex flex-col gap-2 text-sm">
                  {lines.map((line, i) => (
                    <li key={i} className="flex gap-2">
                      <span
                        aria-hidden="true"
                        className="mt-0.75 shrink-0 text-brand [&_svg]:size-4"
                      >
                        <CheckIcon />
                      </span>
                      <span className="min-w-0 wrap-anywhere">{line}</span>
                    </li>
                  ))}
                </ul>
                <Button
                  type="button"
                  variant={fits ? "default" : "secondary"}
                  className="mt-auto w-full"
                  aria-label={t("chooseLabel", { name })}
                  onClick={() => onChoose(template)}
                >
                  {t("choose")}
                </Button>
              </Card>
            </li>
          );
        })}
      </ul>
      <p className="text-small text-muted-foreground">{t("noPrice")}</p>
    </>
  );
}
