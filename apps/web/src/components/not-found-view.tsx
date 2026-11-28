import Link from "next/link";
import { buttonVariants, cn } from "@aibos/ui";

// The body of the not-found page, shared by `[locale]/not-found.tsx` (a page that calls
// notFound()) and `global-not-found.tsx` (a URL no route matches). The caller passes the text.
export function NotFoundView({
  title,
  description,
  homeLabel,
  homeHref,
}: {
  title: string;
  description: string;
  homeLabel: string;
  homeHref: string;
}) {
  return (
    <main>
      <h1 className="text-2xl font-semibold">{title}</h1>
      <p className="mt-2 text-muted-foreground">{description}</p>
      <Link href={homeHref} className={cn(buttonVariants({ variant: "outline" }), "mt-6")}>
        {homeLabel}
      </Link>
    </main>
  );
}
