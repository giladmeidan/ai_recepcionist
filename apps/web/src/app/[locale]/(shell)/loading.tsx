import { useTranslations } from "next-intl";

// This route group exists so that `loading.tsx` does not wrap the not-found page. A loading
// boundary makes `notFound()` answer 200 (the response has already started streaming), so a page
// in this group that calls `notFound()` returns 200 with a noindex tag, not 404.
export default function Loading() {
  const t = useTranslations("Loading");

  return (
    <main>
      <p role="status" className="text-muted-foreground">
        {t("label")}
      </p>
    </main>
  );
}
