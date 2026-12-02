// Shared by the tests that render something containing the language switch (`LocaleSwitch`) outside
// Next. There `useSearchParams()` returns `null`, and the switch calls `.toString()` on it; so the
// two hooks it reads are given a fixed answer, and the rest of `next/navigation` (the redirect and
// not-found helpers, whose errors the tests assert) stays real. Use it from a test file as
//
//   vi.mock("next/navigation", async (original) =>
//     (await import("<path>/test-support/navigation")).withNavigation(await original()));
//
// `LocaleSwitch` itself is not changed to accept `null` for the tests' sake.
export function withNavigation<T extends object>(
  original: T,
  pathname: () => string | null = () => "/",
): T {
  return {
    ...original,
    usePathname: pathname,
    useSearchParams: () => new URLSearchParams(),
  };
}
