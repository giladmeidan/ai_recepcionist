import { useTranslations } from "next-intl";
import { BrandLogo, Card } from "@aibos/ui";
import { LocaleSwitch } from "./locale-switch";

// The frame of the signed-out pages (sign-in, sign-up, forgot and reset password, home), after the
// owner's sign-in mockup (tasks/evidence/T216/reference-sign-in.webp). Self-contained like
// `HeaderFrame`: it reads the product name (`Header`) and the editorial words (`AuthEditorial`) and puts
// the language switch at the header's end. `useTranslations`, no cookie and no header read: who the person
// is is the page's or its layout's question.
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
// From `lg` the whole sign-in panel fits a laptop's first screen (a 1440 x 780 window): the header is
// 84 px, the panel's own spacing is tight and the row's bottom padding is 24 px, so nothing is below the
// fold. Taller windows centre it with more air.
//
// The ground is the mockup's: a cool wash from the page grey to a soft blue at the end edge, a white
// haze behind the panel. From `xl` an architectural drawing (a curved glass building at the end edge, a
// soft arc at the bottom start) sits behind the content. In Hebrew the composition mirrors (the
// editorial at the right, the building at the left, flipped with it); the logo never mirrors.
export function AuthFrame({ children }: { children: React.ReactNode }) {
  const header = useTranslations("Header");
  const t = useTranslations("AuthEditorial");
  return (
    <div className="relative isolate flex flex-1 flex-col overflow-x-clip bg-background">
      <Ground />
      <ArchitecturalVisual />
      <SoftArc />
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between gap-4 px-4 py-4 sm:px-6 lg:px-8 lg:py-5 xl:max-w-360 xl:px-12">
        <BrandLogo name={header("productName")} size={28} />
        <LocaleSwitch />
      </header>
      <div className="mx-auto grid w-full max-w-6xl flex-1 content-start items-center gap-10 px-4 pb-12 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,30rem)] lg:content-center lg:gap-12 lg:px-8 lg:pb-6 xl:max-w-360 xl:grid-cols-[28rem_30rem_minmax(0,1fr)] xl:gap-16 xl:px-12">
        <Card
          variant="panel"
          className="mx-auto w-full max-w-120 bg-card/95 lg:col-start-2 lg:row-start-1 lg:py-6"
        >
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

// The page's ground, after the mockup: the page grey at the start, washing to a soft blue (the cobalt
// tint mixed with the faint grey) at the end edge, and a white haze where the panel stands. Theme
// colours only. Flipped in RTL with the rest of the composition. Decorative.
const GROUND = [
  "radial-gradient(55% 75% at 48% 48%, color-mix(in oklab, var(--card) 85%, transparent) 0%, transparent 70%)",
  "linear-gradient(100deg, var(--background) 0%, var(--background) 25%, color-mix(in oklab, var(--accent) 70%, var(--secondary)) 70%, color-mix(in oklab, var(--accent-border) 45%, var(--secondary)) 100%)",
].join(", ");

function Ground() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 -z-20 rtl:-scale-x-100"
      style={{ backgroundImage: GROUND }}
    />
  );
}

// A curved glass building, after the mockup: seen from below, its floors sweep in from the far edge
// and down toward the panel, white slabs between ribbons of blue glass with mullions, a white wing
// behind them and a darker glass tower at the top corner. Theme colours mixed in the browser (no hex,
// no image).
//
// Every floor edge is one curve of a family: curve `k` (0 at the top floor, 1 at the bottom) runs from
// the bottom edge at `x = 150 + 230k` up to the far edge at `y = 30 + 830k`, bowing toward the upper
// start, so the floors are thin near the panel and wide at the window's edge, as in perspective. A floor
// is the band between two curves.
//
// It fills the frame's third column at `xl`: its box runs from the window's end edge to 6rem behind the
// panel's end edge, so it overlaps the panel by 6rem. That width is the window's margin outside the
// 90rem column (`--frame`), the column's padding and the panel's gap (7rem), the end track (`--frame`
// less the paddings, gaps, the 28rem and the 30rem: 72rem) and the 6rem:
// `(100% - frame) / 2 + frame - 59rem`. (Written with the variable: the same `min()` nested twice in one
// `calc()` crashes the CSS minifier of the build, lightningcss, with a stack overflow.) The drawing is
// anchored at its panel side (`xMinYMid slice`), so the window's edge, not the box, cuts the far side.
// In RTL it is flipped, so its curves still sweep in from the outer edge. Decorative: `aria-hidden`, and
// the pointer passes through it. Below `xl` the panel would cover most of it, so it is not drawn.
const W = 600;
const H = 900;
const round = (n: number) => Math.round(n * 10) / 10;
function floorCurve(k: number) {
  const left = 150 + 230 * k;
  const top = 30 + 830 * k;
  return {
    left,
    top,
    cx: round(left + 0.25 * (W - left)),
    cy: round(top + 0.25 * (H - top)),
  };
}
function curve(k: number) {
  const c = floorCurve(k);
  return `M${round(c.left)} ${H}Q${c.cx} ${c.cy} ${W} ${round(c.top)}`;
}
function band(from: number, to: number) {
  const a = floorCurve(from);
  const b = floorCurve(to);
  return (
    `M${round(a.left)} ${H}Q${a.cx} ${a.cy} ${W} ${round(a.top)}` +
    `L${W} ${round(b.top)}Q${b.cx} ${b.cy} ${round(b.left)} ${H}Z`
  );
}

// White slabs and glass ribbons, top to bottom.
const SLABS: [number, number][] = [
  [0, 0.14],
  [0.34, 0.46],
  [0.62, 0.73],
  [0.86, 1.4],
];
const GLASS: [number, number][] = [
  [0.14, 0.34],
  [0.46, 0.62],
  [0.73, 0.86],
];
const MULLIONS = Array.from({ length: 12 }, (_, i) => 200 + i * 34);
const TOWER = "M600 0H500C506 70 540 150 600 200Z";
const WING = `M340 0C300 300 170 560 0 760V${H}H150Q262.5 247.5 ${W} 30V0Z`;

const stop = (colour: string, offset: string, opacity = 1) => (
  <stop offset={offset} style={{ stopColor: colour, stopOpacity: opacity }} />
);
const GLASS_DEEP = "color-mix(in oklab, var(--primary) 40%, var(--accent-border))";
const GLASS_LIGHT = "color-mix(in oklab, var(--primary) 12%, var(--accent-border))";
const SLAB_SHADE = "color-mix(in oklab, var(--accent-border) 35%, var(--secondary))";

function ArchitecturalVisual() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-y-0 end-0 -z-10 [--frame:min(100%,90rem)] w-[calc((100%_-_var(--frame))/2_+_var(--frame)_-_59rem)] max-xl:hidden"
    >
      <svg
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="xMinYMid slice"
        className="size-full rtl:-scale-x-100"
      >
        <defs>
          <linearGradient id="auth-frame-wing" x1="0" y1="0" x2="1" y2="1">
            {stop("var(--card)", "0")}
            {stop(SLAB_SHADE, "1")}
          </linearGradient>
          <linearGradient id="auth-frame-glass-fill" x1="0" y1="1" x2="1" y2="0">
            {stop(GLASS_LIGHT, "0")}
            {stop(GLASS_DEEP, "1")}
          </linearGradient>
          <linearGradient id="auth-frame-slab" x1="0" y1="0" x2="0" y2="1">
            {stop("var(--card)", "0")}
            {stop(SLAB_SHADE, "1")}
          </linearGradient>
          <clipPath id="auth-frame-glass">
            {GLASS.map(([from, to]) => (
              <path key={from} d={band(from, to)} />
            ))}
            <path d={TOWER} />
          </clipPath>
        </defs>
        {/* The white wing behind the floors, sweeping from the top edge toward the panel. */}
        <path d={WING} fill="url(#auth-frame-wing)" className="stroke-border" strokeWidth="1" />
        {/* The darker glass tower at the top corner. */}
        <path d={TOWER} fill="url(#auth-frame-glass-fill)" />
        {/* The floors: glass ribbons, then the white slabs over their edges. */}
        {GLASS.map(([from, to]) => (
          <path key={from} d={band(from, to)} fill="url(#auth-frame-glass-fill)" />
        ))}
        <g clipPath="url(#auth-frame-glass)" className="fill-none stroke-card/40" strokeWidth="1">
          {MULLIONS.map((x) => (
            <path key={x} d={`M${x} 0V${H}`} />
          ))}
          {GLASS.map(([from, to]) => (
            <path key={from} d={curve((from + to) / 2)} />
          ))}
        </g>
        {SLABS.map(([from, to]) => (
          <path key={from} d={band(from, to)} fill="url(#auth-frame-slab)" />
        ))}
        <g className="fill-none stroke-accent-border" strokeWidth="1">
          {SLABS.map(([from, to]) => (
            <path key={from} d={curve(to)} />
          ))}
        </g>
      </svg>
    </div>
  );
}

// The mockup's soft arc at the bottom start: a white dome on the page ground, rising from beyond the
// start edge and coming down under the panel's start, edged with a hairline, fading toward its top.
// Decorative, behind the content, from `xl` only, mirrored in RTL with the rest of the composition.
// Stretched to its box (`preserveAspectRatio="none"`), so its stroke does not scale.
function SoftArc() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute bottom-0 start-0 -z-10 h-[min(18rem,32vh)] w-[min(62%,58rem)] max-xl:hidden"
    >
      <svg viewBox="0 0 800 300" preserveAspectRatio="none" className="size-full rtl:-scale-x-100">
        <defs>
          <linearGradient id="auth-frame-arc" x1="0" y1="0" x2="0" y2="1">
            {stop("var(--card)", "0", 0.55)}
            {stop("var(--card)", "1", 0.95)}
          </linearGradient>
        </defs>
        <path
          d="M-80 300C40 90 360 20 610 110C700 142 760 210 800 300Z"
          fill="url(#auth-frame-arc)"
          className="stroke-border"
          strokeWidth="1"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    </div>
  );
}
