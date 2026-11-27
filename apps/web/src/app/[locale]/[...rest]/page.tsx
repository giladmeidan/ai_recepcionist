import { notFound } from "next/navigation";

// Any path under a locale that no page matches ends in the localized not-found page.
export default function CatchAllPage() {
  notFound();
}
