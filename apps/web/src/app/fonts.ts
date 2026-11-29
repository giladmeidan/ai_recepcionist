import { IBM_Plex_Mono, IBM_Plex_Sans, IBM_Plex_Sans_Hebrew } from "next/font/google";

// The owner's design fonts (docs/design/README.md): IBM Plex Sans Hebrew for Hebrew, IBM Plex Sans
// for Latin, IBM Plex Mono for technical details (IDs). Weights 400 and 500 only. `next build`
// downloads the files from Google Fonts once and serves them from our own host, so the browser
// never calls Google; it also means the build needs network (see apps/web/README.md).
//
// `next/font` reads these calls at compile time, so every option is written out as a literal; a
// shared object spread into the calls would be refused. `packages/ui/src/styles/globals.css` maps
// the variables below to `--font-sans` and `--font-mono`.
export const plexSansHebrew = IBM_Plex_Sans_Hebrew({
  subsets: ["hebrew", "latin"],
  weight: ["400", "500"],
  display: "swap",
  variable: "--font-plex-sans-hebrew",
});

export const plexSans = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500"],
  display: "swap",
  variable: "--font-plex-sans",
});

export const plexMono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  display: "swap",
  variable: "--font-plex-mono",
});

// The classes for `<html>`: they define the three variables for the whole document.
export const fontVariables = [plexSansHebrew.variable, plexSans.variable, plexMono.variable].join(
  " ",
);
