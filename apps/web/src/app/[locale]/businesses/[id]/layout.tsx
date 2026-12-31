import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { AppSidebar } from "../../../../components/app-sidebar";
import { BusinessFrame } from "../../../../components/business-frame";
import { BusinessNavigation, PageColumn } from "../../../../components/business-navigation";
import { BusinessLoadError } from "../../../../components/business-load-error";
import { HeaderFrame } from "../../../../components/header-frame";
import {
  loadBrain,
  loadBusiness,
  loadDiaryMode,
  loadWaitingChats,
  loadWaitingCount,
} from "../../../../business/load";
import { parseBusinessId } from "../../../../business/id";
import { canEdit } from "../../../../business/labels";
import { routing } from "../../../../i18n/routing";

// The decision that gives a real 404 (or a real 307 to sign-in) for a business, made in a layout
// because a layout runs before any loading boundary below it. No `loading.tsx` may exist above this
// segment (`route-boundaries.test.ts`): a loading boundary starts the response before `notFound()`
// runs, so every not-found would answer 200. For that reason the dashboard also has no streamed
// loading screen of its own.
//
// In order: the id is checked as a UUID first, so a malformed id reaches neither the session check
// nor the API and the answer reveals nothing about any business; then the session; then the API.
// "Not yours" and "does not exist" are the same 404 page. A page reads the same data through
// `business/load.ts` (cached for the request: one API call each).
//
// The sidebar shows the business's name, so it is drawn only from this request's `ok` answer. The
// error state has no business and gets the header instead (T073 D5, D3), with the account link and
// sign-out (T075 D2: the sidebar has them, so the header must, or the owner cannot leave). The page's column (`PageColumn`) is beside
// the sidebar from `md` and below it on a phone; it is fluid up to 1200 px (T216, centred in what the
// sidebar leaves), and `min-w-0` lets a wide child shrink it rather than scroll the page sideways. A workspace page
// ("שיחות", `data-workspace`) takes the whole width with a narrower margin, so the open chat spreads as far as it can (T327).
//
// A move between the pages of one business (T371, `business-navigation.tsx`) does not run this layout again: each page
// must decide 404 and sign-in for itself, whatever its own comment says of this layout, and the sidebar asks `menu/route.ts` for its numbers.
export default async function BusinessLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string; id: string }>;
}) {
  const { locale, id: rawId } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const id = parseBusinessId(rawId);
  if (id === null) notFound();

  const result = await loadBusiness(locale, id);
  if (result.status === "error") {
    // Shown only when this business's frame has nothing from before (`BusinessFrame`).
    return (
      <BusinessFrame
        businessId={id}
        tree={null}
        failed={
          <HeaderFrame account="link">
            <BusinessLoadError id={id} />
          </HeaderFrame>
        }
      />
    );
  }
  // Only for the city under the name, the badges of what waits and our diary's entry, so a Brain, a count or a mode
  // that cannot be read costs those and not the page. The badges are for who can decide.
  const decides = canEdit(result.business.role);
  const [read, waiting, mode, chats] = await Promise.all([
    loadBrain(locale, id),
    decides ? loadWaitingCount(locale, id) : null,
    loadDiaryMode(locale, id),
    decides ? loadWaitingChats(locale, id) : null,
  ]);
  const city = read.status === "ok" ? (read.brain.location?.city ?? null) : null;
  return (
    <BusinessFrame
      businessId={id}
      tree={
        <BusinessNavigation businessId={id}>
          <div className="flex flex-1 flex-col md:flex-row">
            <AppSidebar
              business={result.business}
              city={city}
              decides={decides}
              waiting={waiting}
              chats={chats}
              diary={mode === null ? null : mode === "own"}
            />
            <PageColumn>{children}</PageColumn>
          </div>
        </BusinessNavigation>
      }
    />
  );
}
