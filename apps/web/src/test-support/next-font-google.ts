// `next/font/google` only works inside the Next compiler, which replaces each call with the font's
// files at build time; outside it the module is empty. Vitest aliases it to this stand-in
// (vitest.config.ts), so a component that imports `app/fonts.ts` can be rendered in a test. It
// returns what the real call returns, with a made-up class name; the test that checks the options
// (`app/fonts.test.ts`) mocks the module itself.
type Options = { variable?: string };

function loader(family: string) {
  return (options: Options = {}) => ({
    className: `font-${family}`,
    style: { fontFamily: family },
    variable: `variable-${options.variable ?? family}`,
  });
}

export const IBM_Plex_Sans_Hebrew = loader("IBM Plex Sans Hebrew");
export const IBM_Plex_Sans = loader("IBM Plex Sans");
export const IBM_Plex_Mono = loader("IBM Plex Mono");
