import { notFound } from "next/navigation";
import { storedValues } from "../../../../../../../business/details-forms";
import { parseBusinessId as parseId } from "../../../../../../../business/id";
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

// One entry of a section's list, to edit or delete. The entry is looked up in this business's own Brain, so
// an id of anything else is a 404.
export default async function EntryPage({
  params,
}: {
  params: SectionParams & Promise<{ entry: string }>;
}) {
  const { locale, id, section, form } = await listParams(params);
  const entryId = parseId((await params).entry);
  if (entryId === null) notFound();
  const details = await loadBrainPage(locale, id);
  if (details.status === "error") {
    const title = await sectionTitle(locale, section);
    const path = `${detailsPath(id, section)}/${entryId}`;
    return <DetailsLoadError locale={locale} title={title} path={path} />;
  }
  const values = storedValues(form, details.brain, entryId);
  if (values === null) notFound();
  return <EntryView form={form} entry={{ id: entryId, values }} details={details} />;
}
