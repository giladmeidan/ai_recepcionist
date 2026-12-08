import { useTranslations } from "next-intl";
import { BrandLogo, Card } from "@aibos/ui";
import { LocaleSwitch } from "./locale-switch";

// The frame of the signed-out pages (sign-in, sign-up, forgot and reset password, home), after the
// owner's sign-in mockup (tasks/evidence/T216/reference-sign-in.webp). Self-contained like
// `HeaderFrame`: it reads the product name (`Header`) and the editorial words (`AuthEditorial`) and puts
// the language switch at the header's end. `useTranslations`, no cookie and no header read, so the home
// page stays static.
//
// The logo is at the top start, the switch at the end. Then the panel (the kit's raised
// `Card variant="panel"`, at most 480 px) holding the page, which brings its own `<main>` and the page's
// one `h1`, and the editorial: a headline (a paragraph, not a heading), its second line in cobalt, one
// muted line and a short cobalt rule. The panel comes first in the markup, so a screen reader and the
// Tab key meet the form before the brand words; from `lg` the grid puts the editorial in the start
// column and the panel at the end. Below `lg` it is one column: the panel centred, then the headline
// condensed (the `h1` step instead of the display, no rule) under it. The start column is at least
// about 27rem wide from `lg` (the tighter padding and gap at `lg`, a 28rem track at `xl`, the lead's own
// `max-w-md`), so the Hebrew headline's longer line, about 26.5rem at the display size, stays on one line.
//
// From `xl` an architectural drawing (a curved tower at the end edge, a soft arc at the bottom start;
// token colours, no image, no gradient) sits behind the content. In Hebrew the composition mirrors
// (the editorial at the right, the tower at the left, flipped with it); the logo never mirrors.
export function AuthFrame({ children }: { children: React.ReactNode }) {
  const header = useTranslations("Header");
  const t = useTranslations("AuthEditorial");
  return (
    <div className="relative isolate flex flex-1 flex-col overflow-x-clip bg-background">
      <ArchitecturalVisual />
      <SoftArc />
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between gap-4 px-4 py-4 sm:px-6 lg:px-8 lg:py-8 xl:max-w-360 xl:px-12">
        <BrandLogo name={header("productName")} size={28} />
        <LocaleSwitch />
      </header>
      <div className="mx-auto grid w-full max-w-6xl flex-1 content-start items-center gap-10 px-4 pb-12 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,30rem)] lg:content-center lg:gap-12 lg:px-8 lg:pb-20 xl:max-w-360 xl:grid-cols-[28rem_30rem_minmax(0,1fr)] xl:gap-16 xl:px-12">
        <Card variant="panel" className="mx-auto w-full max-w-120 lg:col-start-2 lg:row-start-1">
          {children}
        </Card>
        <div className="mx-auto w-full max-w-120 text-center lg:col-start-1 lg:row-start-1 lg:max-w-none lg:text-start">
          <p className="text-h1 text-foreground lg:text-display">
            {t("headline")}
            <span className="block text-brand">{t("headlineAccent")}</span>
          </p>
          <p className="mt-3 text-muted-foreground lg:mt-6 lg:max-w-md lg:text-lg lg:leading-relaxed">
            {t("description")}
          </p>
          <div aria-hidden="true" className="mt-8 h-0.5 w-12 rounded-full bg-brand max-lg:hidden" />
        </div>
      </div>
    </div>
  );
}

// A curved tower of white floor plates and glass, drawn with the theme's tints (no hex, no gradient,
// no image), after the mockup: behind it a taller grey tower with its facade lines, in front the white
// facade sweeping from the top edge down toward the panel, its glass in the soft cobalt with mullions
// along the curve, and a lower white wall sweeping in under it. The floor plates are the building's own
// curved slab edges seen through the glass: white bands with a cobalt hairline at each side, clipped to
// the glass's outline, so each one starts on the glass's edge and runs out at the window's, with no loose
// end in the air.
//
// It fills the frame's third column at `xl`: its box runs from the window's end edge to 6rem behind the
// panel's end edge, so it overlaps the panel by 6rem (where only the facade's sweep is). That width is
// the window's margin outside the 90rem column (`--frame`), the column's padding and the panel's gap
// (7rem), the end track (`--frame` less the paddings, gaps, the 28rem and the 30rem: 72rem) and the
// 6rem: `(100% - frame) / 2 + frame - 59rem`. (Written with the variable: the same `min()` nested twice
// in one `calc()` crashes the CSS minifier of the build, lightningcss, with a stack overflow.) The
// drawing is anchored at its panel side (`xMinYMid slice`), so the window's edge, not the box, cuts the
// far side, and every shape starts at the top edge or the far side: no corner shows under the header.
// In RTL it is flipped, so its curves still sweep in from the outer edge. Decorative: `aria-hidden`, and
// the pointer passes through it. Below `xl` the panel would cover most of it, so it is not drawn.
const GLASS = "M480 40C438 294 351 588 177 900H480Z";
const SLABS = [170, 290, 410, 530].map((y) => `M150 ${y + 170}Q330 ${y + 30} 480 ${y}`);

function ArchitecturalVisual() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-y-0 end-0 -z-10 [--frame:min(100%,90rem)] w-[calc((100%_-_var(--frame))/2_+_var(--frame)_-_59rem)] max-xl:hidden"
    >
      <svg
        viewBox="0 0 480 900"
        preserveAspectRatio="xMinYMid slice"
        className="size-full rtl:-scale-x-100"
      >
        <defs>
          <clipPath id="auth-frame-glass">
            <path d={GLASS} />
          </clipPath>
        </defs>
        {/* The taller tower behind, in the faint grey, with its facade lines. */}
        <path
          d="M480 0H240C234 190 226.5 380 220.5 600H480Z"
          className="fill-secondary stroke-border"
          strokeWidth="1"
        />
        <g className="fill-none stroke-border" strokeWidth="1">
          <path d="M480 0V600" />
          <path d="M300 0C297 200 292.5 400 288 600" />
          <path d="M360 0C358.5 200 355.5 400 354 600" />
          <path d="M420 0C420 200 418.5 400 418.5 600" />
        </g>
        {/* The white facade, from the top edge, with a hairline along its sweep. */}
        <path
          d="M480 0H339C306 250 210 540 51 900H480Z"
          className="fill-card stroke-border"
          strokeWidth="1"
        />
        <path
          d="M480 18C444 268 354 552 192 900"
          className="fill-none stroke-border"
          strokeWidth="1"
        />
        {/* The glass, in the soft cobalt, with its mullions along the curve. */}
        <path d={GLASS} className="fill-accent stroke-accent-border" strokeWidth="1" />
        <g className="fill-none stroke-accent-border" strokeWidth="1">
          <path d="M480 150C453 384 396 646 285 900" />
          <path d="M480 280C465 476 432 700 381 900" />
          <path d="M480 420C474 576 459 752 441 900" />
        </g>
        {/* The floor plates: the slabs' curved edges seen through the glass, cut by its outline. */}
        <g
          clipPath="url(#auth-frame-glass)"
          className="fill-none stroke-accent-border"
          strokeWidth="10"
        >
          {SLABS.map((d) => (
            <path key={d} d={d} />
          ))}
        </g>
        <g clipPath="url(#auth-frame-glass)" className="fill-none stroke-card" strokeWidth="8">
          {SLABS.map((d) => (
            <path key={d} d={d} />
          ))}
        </g>
        {/* The lower wall, white, sweeping in from the far side under the glass, with its bands. */}
        <path
          d="M480 610C357 660 243 768 180 900H480Z"
          className="fill-card stroke-border"
          strokeWidth="1"
        />
        <g className="fill-none stroke-border" strokeWidth="1">
          <path d="M480 662C378 704 288 790 237 900" />
          <path d="M480 722C399 756 333 826 297 900" />
        </g>
      </svg>
    </div>
  );
}

// The mockup's soft arc at the bottom start: a white dome on the page ground, rising from beyond the
// start edge and coming down under the panel's start, edged with a hairline. Decorative, behind the
// content, from `xl` only, mirrored in RTL with the rest of the composition. Stretched to its box
// (`preserveAspectRatio="none"`), so its stroke does not scale.
function SoftArc() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute bottom-0 start-0 -z-10 h-72 w-[min(60%,56rem)] max-xl:hidden"
    >
      <svg viewBox="0 0 800 300" preserveAspectRatio="none" className="size-full rtl:-scale-x-100">
        <path
          d="M-80 300C40 90 360 20 610 110C700 142 760 210 800 300Z"
          className="fill-card/70 stroke-border"
          strokeWidth="1"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    </div>
  );
}
