import { loadBrainPage } from "../../../../../../../business/load";
import {
  listParams,
  sectionMetadata,
  sectionTitle,
  type SectionParams,
} from "../../../../../../../business/details-page";
import { detailsPath } from "../../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../../components/details-load-error";
import { EntryView } from "../../../../../../../components/details-section";

export const generateMetadata = sectionMetadata;

// Adds an entry to a section's list.
export default async function NewEntryPage({ params }: { params: SectionParams }) {
  const { locale, id, section, form } = await listParams(params);
  const details = await loadBrainPage(locale, id);
  if (details.status === "error") {
    const title = await sectionTitle(locale, section);
    const path = `${detailsPath(id, section)}/new`;
    return <DetailsLoadError locale={locale} title={title} path={path} />;
  }
  return <EntryView form={form} entry={null} details={details} />;
}
