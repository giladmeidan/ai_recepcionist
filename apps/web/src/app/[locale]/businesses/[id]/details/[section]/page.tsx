import { loadBrainPage } from "../../../../../../business/load";
import { rememberedChange } from "../../../../../../business/saved-change";
import {
  sectionMetadata,
  sectionParams,
  sectionTitle,
  type SectionParams,
} from "../../../../../../business/details-page";
import { detailsPath, receptionistPath } from "../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../components/details-load-error";
import { SectionView } from "../../../../../../components/details-section";
import { redirect } from "../../../../../../i18n/navigation";

export const generateMetadata = sectionMetadata;

// One section of a business's details. Who may be here is the layout's decision, as on the landing page.
export default async function SectionPage({ params }: { params: SectionParams }) {
  const { locale, id, section } = await sectionParams(params);
  // The preferences have a screen of their own (T211): what was bookmarked or linked before comes there.
  if (section === "preferences") return redirect({ href: receptionistPath(id), locale });
  const details = await loadBrainPage(locale, id);
  if (details.status === "error") {
    const title = await sectionTitle(locale, section);
    return <DetailsLoadError locale={locale} title={title} path={detailsPath(id, section)} />;
  }
  return <SectionView section={section} details={details} note={await rememberedChange()} />;
}
