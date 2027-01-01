"use client";

import { useLocale, useTranslations } from "next-intl";
import { Alert, Badge, buttonVariants, Card } from "@aibos/ui";
import type { Gate, GateId } from "../api/snapshots";
import {
  detailsPath,
  integrationsPath,
  receptionistPath,
  simulationPath,
} from "../business/sections";
import { simulationRunning } from "../business/publish-state";
import { getPathname } from "../i18n/navigation";
import { scenarioPath } from "../simulation/choose";
import { setupPath } from "../setup/paths";
import { useCatalog } from "./setup-parts";

// The conditions to publish (T307), as the server computes them (`snapshots/gates.py`): each is passed or not, a
// failing one names what stops it and links to where it is put right. The screen decides nothing here; it words
// the codes the API sends. A code it does not know is "an item this screen does not know", never the raw id.

const DOCUMENT_CODES = ["no_services", "no_weekly_hours", "document_too_large"] as const;
const HANDOFF_CODES = ["handoff_off", "no_handoff_rule"] as const;
const CALENDAR_CODES = ["calendar_needs_reconnect"] as const;
const WHATSAPP_CODES = ["whatsapp_needs_reconnect"] as const;
// The simulation gate's items (T306 D7): a code, and after a colon what it is about (the passed/total of a run below
// the mark; the key of a scenario in which a safety check failed, or that failed in a short test). A scenario is named by what kind it is, which the key
// starts with (`service.<id>`, `handoff.<condition>`, or the whole key for the others): no name of the draft is in it.
const SIMULATION_CODES = [
  "simulation_missing",
  "simulation_stale",
  "simulation_running",
  "simulation_below_mark",
  "simulation_safety_failed",
  "simulation_short_failed",
] as const;
// The items that name a scenario: one with a failed safety check, and one that failed in a short test (T369).
const NAMES_SCENARIO = ["simulation_safety_failed", "simulation_short_failed"];
// A scenario key is a code that goes into an address: only its plain characters are linked.
const KEY_PATTERN = /^[A-Za-z0-9._-]{1,120}$/;
const SCENARIO_KINDS = [
  "service",
  "policy",
  "handoff",
  "unknown",
  "out_of_policy",
  "booking_off",
  "language_switch",
  "booking_free",
  "booking_busy",
] as const;
// Where each is put right on "הגדרות המזכירה" (T301's cards): the switch, or the rules.
const HANDOFF_ANCHOR = {
  handoff_off: "receptionist-permissions",
  no_handoff_rule: "receptionist-rules",
};

// The first few, then "and N more" (the setup panel's way): a draft that lacks a dozen facts is not a screen of bullets.
const SHOWN = 8;

function Items({ names }: { names: string[] }) {
  const t = useTranslations("Publish.gates");
  return (
    <ul className="mt-1 list-disc ps-5">
      {names.slice(0, SHOWN).map((name, index) => (
        <li key={`${index}-${name}`}>{name}</li>
      ))}
      {names.length > SHOWN && (
        <li className="list-none text-muted-foreground">
          {t("more", { count: names.length - SHOWN })}
        </li>
      )}
    </ul>
  );
}

// What a gate's items are called: the catalog's label of a requirement, the document's own sentences for its codes
// (the document's and the handoff's).
export function useItemNames(gate: GateId) {
  const t = useTranslations("Publish.gates");
  const catalog = useCatalog();
  return (items: readonly string[]): string[] =>
    items.map((item) => {
      if (gate === "document") {
        const code = DOCUMENT_CODES.find((known) => known === item);
        return code ? t(`document.${code}`) : t("unknownItem");
      }
      if (gate === "handoff") {
        const code = HANDOFF_CODES.find((known) => known === item);
        return code ? t(`handoff.items.${code}`) : t("unknownItem");
      }
      if (gate === "calendar") {
        const code = CALENDAR_CODES.find((known) => known === item);
        return code ? t(`calendar.items.${code}`) : t("unknownItem");
      }
      if (gate === "whatsapp") {
        const code = WHATSAPP_CODES.find((known) => known === item);
        return code ? t(`whatsapp.items.${code}`) : t("unknownItem");
      }
      if (gate === "simulation") {
        const colon = item.indexOf(":");
        const code = SIMULATION_CODES.find(
          (known) => known === (colon < 0 ? item : item.slice(0, colon)),
        );
        const about = colon < 0 ? "" : item.slice(colon + 1);
        if (code === "simulation_below_mark") {
          const counts = /^(\d+)\/(\d+)$/.exec(about);
          return counts
            ? t("simulation.items.simulation_below_mark", {
                passed: Number(counts[1]),
                total: Number(counts[2]),
              })
            : t("unknownItem");
        }
        if (code === "simulation_safety_failed" || code === "simulation_short_failed") {
          const kind = SCENARIO_KINDS.find((known) => known === about.split(".")[0]);
          return kind
            ? t(`simulation.items.${code}`, {
                scenario: t(`simulation.scenarios.${kind}`),
              })
            : t("unknownItem");
        }
        return code && colon < 0 ? t(`simulation.items.${code}`) : t("unknownItem");
      }
      return catalog(item, "label") ?? t("unknownItem");
    });
}

// Where each thing that stops the `document` gate is put right. "שיחת ניסיון" refuses a draft for the same codes
// (T368) and links the same way.
export function useDocumentFixes(businessId: string) {
  const t = useTranslations("Publish.gates");
  const locale = useLocale();
  return (items: readonly string[]): { label: string; href: string }[] => {
    const to = (path: string) => getPathname({ href: path, locale });
    const fixes = [];
    if (items.includes("no_services")) {
      fixes.push({
        label: t("document.toServices"),
        href: to(detailsPath(businessId, "services")),
      });
    }
    if (items.includes("no_weekly_hours")) {
      fixes.push({ label: t("document.toHours"), href: to(detailsPath(businessId, "hours")) });
    }
    if (items.includes("document_too_large")) {
      fixes.push({ label: t("document.toDetails"), href: to(detailsPath(businessId)) });
    }
    return fixes;
  };
}

function GateRow({
  gate,
  businessId,
  shortFailed,
}: {
  gate: Gate;
  businessId: string;
  shortFailed: boolean;
}) {
  const t = useTranslations("Publish.gates");
  const locale = useLocale();
  const names = useItemNames(gate.id)(gate.items);
  const apart = useItemNames(gate.id)(gate.apart ?? []);
  const href = (path: string) => getPathname({ href: path, locale });
  const documentFixes = useDocumentFixes(businessId);
  // A run that has not ended has not failed (T363).
  const running = simulationRunning(gate);
  const fixes: { label: string; href: string }[] = [];
  if (!gate.passed) {
    switch (gate.id) {
      case "document":
        fixes.push(...documentFixes(gate.items));
        break;
      case "critical_facts":
        fixes.push(
          { label: t("critical_facts.toSetup"), href: href(setupPath(businessId)) },
          { label: t("critical_facts.toDetails"), href: href(detailsPath(businessId)) },
        );
        break;
      case "critical_conflicts":
        fixes.push({
          label: t("critical_conflicts.toSuggestions"),
          href: href(detailsPath(businessId)),
        });
        break;
      case "handoff": {
        const first = HANDOFF_CODES.find((known) => known === gate.items[0]);
        const anchor = first ? HANDOFF_ANCHOR[first] : null;
        fixes.push({
          label: t("handoff.toSettings"),
          href: href(receptionistPath(businessId)) + (anchor ? `#${anchor}` : ""),
        });
        break;
      }
      // T303: the Google Calendar needs reconnecting while booking is on; it is reconnected on "חיבורים".
      case "calendar":
        fixes.push({
          label: t("calendar.toIntegrations"),
          href: href(integrationsPath(businessId)),
        });
        break;
      // T318: the WhatsApp number's token or number was refused at its last check; reconnected on "חיבורים".
      case "whatsapp":
        fixes.push({
          label: t("whatsapp.toIntegrations"),
          href: href(integrationsPath(businessId)),
        });
        break;
      // T306: the scenarios run on this draft; the screen of "סימולציה" runs and shows them.
      case "simulation":
        fixes.push({
          label: t("simulation.toSimulation"),
          href: href(simulationPath(businessId)),
        });
        // A failed safety check, or a failed scenario of a short test, names its scenario: its own link, since the kind alone does not say which
        // service or policy it was (the key is the scenario's, a code, never a name).
        for (const item of gate.items.slice(0, SHOWN)) {
          const [code, key] = [item.slice(0, item.indexOf(":")), item.slice(item.indexOf(":") + 1)];
          const kind = SCENARIO_KINDS.find((known) => known === key.split(".")[0]);
          if (NAMES_SCENARIO.includes(code) && kind && KEY_PATTERN.test(key)) {
            fixes.push({
              label: t("simulation.toScenario", { scenario: t(`simulation.scenarios.${kind}`) }),
              href: href(scenarioPath(businessId, key)),
            });
          }
        }
        break;
    }
  }
  return (
    <li
      data-gate={gate.id}
      data-passed={gate.passed}
      className="flex flex-col gap-2 border-t px-5 py-4 first:border-t-0"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="min-w-0 text-sm font-medium text-foreground">{t(`${gate.id}.title`)}</h3>
        {/* The words say it, not the colour alone. */}
        <Badge tone={gate.passed ? "success" : running ? "neutral" : "danger"} check={gate.passed}>
          {gate.passed ? t("passed") : running ? t("running") : t("failed")}
        </Badge>
      </div>
      {/* The simulation's items are whole sentences of their own: she may have been tested and failed. */}
      {!gate.passed && gate.id !== "document" && gate.id !== "simulation" && (
        <p className="text-sm text-muted-foreground">{t(`${gate.id}.hint`)}</p>
      )}
      {!gate.passed && names.length > 0 && <Items names={names} />}
      {/* The short test's card is gone once it ran, so the two ways on are said here (T385). */}
      {gate.id === "simulation" && !gate.passed && !running && shortFailed && (
        <p data-short-failed className="text-sm text-muted-foreground">
          {t("simulation.afterShort")}
        </p>
      )}
      {apart.length > 0 && (
        <div className="text-sm text-muted-foreground">
          <p>{t("apartTitle")}</p>
          <Items names={apart} />
        </div>
      )}
      {fixes.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-1">
          {fixes.map((fix) => (
            <a key={fix.href} href={fix.href} className={buttonVariants({ variant: "secondary" })}>
              {fix.label}
            </a>
          ))}
        </div>
      )}
    </li>
  );
}

// The two conditions that stay true of the live version, so they are said also when nothing waits to be published
// (T363): a connection that needs reconnecting, as a warning with the gate's own sentence and link.
function ReconnectAlert({
  id,
  items,
  businessId,
}: {
  id: "calendar" | "whatsapp";
  items: string[];
  businessId: string;
}) {
  const t = useTranslations("Publish.gates");
  const locale = useLocale();
  const names = useItemNames(id)(items);
  return (
    <Alert
      tone="warning"
      actions={
        <a
          href={getPathname({ href: integrationsPath(businessId), locale })}
          className={buttonVariants({ variant: "secondary" })}
        >
          {t(`${id}.toIntegrations`)}
        </a>
      }
    >
      {names.map((name) => (
        <p key={name}>{name}</p>
      ))}
    </Alert>
  );
}

export function ReconnectAlerts({ gates, businessId }: { gates: Gate[]; businessId: string }) {
  return gates.map((gate) =>
    !gate.passed && (gate.id === "calendar" || gate.id === "whatsapp") ? (
      <ReconnectAlert key={gate.id} id={gate.id} items={gate.items} businessId={businessId} />
    ) : null,
  );
}

export function PublishGates({
  gates,
  businessId,
  shortFailed = false,
}: {
  gates: Gate[];
  businessId: string;
  // The run that did not pass was a short one: the gate's items do not say it of a failed safety check.
  shortFailed?: boolean;
}) {
  const t = useTranslations("Publish.gates");
  const passed = gates.filter((gate) => gate.passed).length;
  return (
    <section aria-labelledby="publish-gates">
      <Card className="p-0">
        <div className="px-5 pt-4.5 pb-3.5">
          <h2 id="publish-gates" className="text-h3">
            {t("title")}
          </h2>
          <p className="text-small text-muted-foreground">
            {t("summary", { passed, total: gates.length })}
          </p>
        </div>
        <ul className="border-t">
          {gates.map((gate) => (
            <GateRow key={gate.id} gate={gate} businessId={businessId} shortFailed={shortFailed} />
          ))}
        </ul>
      </Card>
    </section>
  );
}
