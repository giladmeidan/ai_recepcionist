import { useTranslations } from "next-intl";

// Shown while the businesses page asks the API. Same text as the shell's. It lives in the `(list)`
// group on purpose: a loading boundary above `businesses/[id]` would make that segment's `notFound()`
// answer 200 instead of 404 (see `(shell)/loading.tsx`; `route-boundaries.test.ts` guards it).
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
