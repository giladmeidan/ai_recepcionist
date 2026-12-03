import "server-only";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { routing } from "../i18n/routing";
import { LIST_OF, type ListForm } from "./details-forms";
import { businessParams } from "./load";
import { parseSection, type Section } from "./sections";

export type SectionParams = Promise<{ locale: string; id: string; section: string }>;

// The address of a page under a section, checked, or its 404.
export async function sectionParams(params: SectionParams) {
  const { locale, id } = await businessParams(params);
  const section = parseSection((await params).section);
  if (section === null) notFound();
  return { locale, id, section };
}

// The same for a page of one entry: a section with no list has none.
export async function listParams(params: SectionParams) {
  const { locale, id, section } = await sectionParams(params);
  const form: ListForm | undefined = LIST_OF[section];
  if (form === undefined) notFound();
  return { locale, id, section, form };
}

// The name of a section, for its own page title and the title of its error state.
export async function sectionTitle(locale: "he" | "en", section: Section): Promise<string> {
  const t = await getTranslations({ locale, namespace: "Details" });
  return t(`sections.${section}.title`);
}

// Every page under a section has the section's name in the browser's tab. An unknown address has no title
// of its own: the page is the 404.
export async function sectionMetadata({ params }: { params: SectionParams }): Promise<Metadata> {
  const { locale, section: name } = await params;
  const section = parseSection(name);
  if (!hasLocale(routing.locales, locale) || section === null) return {};
  const t = await getTranslations({ locale, namespace: "Details" });
  return { title: t("sectionPageTitle", { section: t(`sections.${section}.title`) }) };
}
