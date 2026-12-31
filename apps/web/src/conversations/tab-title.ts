// The count before the tab's title (T360): `(3) שיחות`. Next writes the title again when the page is drawn or another one is
// opened, so the head is watched and the count is put back.

export const titlePrefix = (waiting: number): string => `(${waiting > 99 ? "99+" : waiting}) `;

export function holdTitlePrefix(
  prefix: string,
  page: Document = document,
  Observer: typeof MutationObserver = MutationObserver,
): () => void {
  // A page with no title yet is left alone: the browser trims the title, so a lone count would be put back for ever.
  const apply = () => {
    const title = page.title;
    if (title !== "" && !title.startsWith(prefix)) page.title = prefix + title;
  };
  const observer = new Observer(apply);
  observer.observe(page.head, { childList: true, subtree: true, characterData: true });
  apply();
  return () => {
    observer.disconnect();
    if (page.title.startsWith(prefix)) page.title = page.title.slice(prefix.length);
  };
}
