import Link from "next/link";
import { buttonVariants, cn } from "@aibos/ui";
import { CompassIcon } from "./auth-icons";

// The body of the not-found page, shared by `[locale]/not-found.tsx` (a page that calls
// notFound()) and `global-not-found.tsx` (a URL no route matches). The caller passes the text.
//
// T217, in the new look: centred in the column, a compass in the soft cobalt tile (as an empty state
// draws its icon; decorative), the title at the page-title step, one muted line, and the way home as
// the page's one action, the primary button.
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
    <main className="flex flex-col items-center py-12 text-center sm:py-20">
      <span
        aria-hidden="true"
        className="flex size-12 items-center justify-center rounded-tile bg-accent text-brand [&_svg]:size-6"
      >
        <CompassIcon />
      </span>
      <h1 className="mt-6 text-h1">{title}</h1>
      <p className="mt-2 max-w-md text-muted-foreground">{description}</p>
      <Link href={homeHref} className={cn(buttonVariants(), "mt-8")}>
        {homeLabel}
      </Link>
    </main>
  );
}
