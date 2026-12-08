# T211 UI/UX review (one round, commit 7afdbb3)

Method: read the brief, `docs/design/README.md` (screen 4 as built), `Config.dc.html`, `docs/design-system.md` usage, the components
(`receptionist-fields.tsx`, `receptionist-suggestions.tsx`, `receptionist-settings.tsx`, `details-form.tsx`, setup card, sidebar item, the
redirect in `details/[section]/page.tsx`), both message files (key sets of `Receptionist` are identical in `he` and `en`), and every screenshot
in `tasks/evidence/T211/` (he/en, 390/1280, suggestion, viewer). I did not run the app (ports 3000/8010 belong to another session); the
findings below come from the code and the screenshots.

Passes, for the record: `lang`/`dir` and logical classes only (no `left`/`right`/`ml-`/`mr-`); no hard-coded user-facing text; the
`SegmentedControl` and `Switch` come from `packages/ui` (44 px segments, 44 px switch label, thumb moves by `inset-inline-start`, so RTL and
LTR are right in the screenshots); every field has a visible label and a hint; heading order h1 > h2 is clean; every suggest answer
(suggested, no_interview, all_set, nothing_to_suggest, five failures) and every decision answer has words in both locales, is in a live region
and takes the focus; the viewer/operator gets values and the suggestion with no control; the load-error state keeps the title and retries the
page; the Hebrew values and quotes in suggestion rows are isolated with `<bdi>`; no horizontal scroll at 390 in either locale; the layout
follows the canvas (two columns on desktop, cards in the canvas's order, left-out parts not drawn disabled) and uses kit tokens.

No blocker. No major.

| # | Severity | Where | What is wrong | How to see it fail |
|---|---|---|---|---|
| 1 | minor | `apps/web/src/components/form-fields.tsx:132-140` (`TextField`: `Textarea`/`Input` used by `receptionist-fields.tsx` for tone, greeting, handoff, topics) | The free-text fields carry no `dir="auto"`, so Hebrew text typed in them is laid out by the page's direction. In English the Hebrew greeting is left-aligned in an LTR box and the sentence's closing punctuation lands at the wrong side of the line. The text is the owner's own and is Hebrew in either locale. | Locale `en`, 390 or 1280: `receptionist-settings-en-390.png`, "Opening line" box: the period and "!" sit away from the words they close; the Hebrew "Tone" value is left-aligned. |
| 2 | minor | `receptionist-fields.tsx:76-84` (the `note` "other languages kept") | In the read-only view the note is a `<p>` placed directly inside the `<dl>` that `Section` opens for a role that may not edit. A `<p>` is not allowed as a child of `<dl>`; screen readers may drop or misread the note. | Sign in as operator or viewer to a business whose stored languages include a code other than he/en (for example `["he","fr","en"]`), open the page, inspect the "שפות" card. |
| 3 | minor | `receptionist-suggestions.tsx:46, 281, 297` (`Outcome`) | Both `Outcome` regions are always in the DOM, empty, as children of a `flex flex-col gap-4` section, so each takes a 16 px gap. The result is a double gap (about 38 px) between the suggest card and the form, against 16 px between every other card. | `receptionist-settings-he-1280.png` and `-390.png`: the gap under "הצעה מתוך הראיון" is about twice the gap between the other cards. Put the live region's margin on the content, or `contents`/absolute-position the empty box. |
| 4 | minor | `receptionist-suggestions.tsx:195-207`, `he.json:1351` / `en.json` `suggest.done.no_interview` | The "no interview yet" answer says "talk to the setup agent" but offers no way to get there; the owner has to find the sidebar item. It is the one answer where the next step is a different screen, and the brief wants every empty state to say what to do next. | Owner of a business with no interview messages presses "הצעה מתוך הראיון"; the info alert has text only. A link to `/setup` (the setup card already builds one with `getPathname`) would close it. |
| 5 | minor | `receptionist-suggestions.tsx:67-87` (`Field`), card order in `receptionist-settings.tsx:43-55` | A suggestion only ever fills empty fields, so every row repeats "כתוב עכשיו / לא מולא" before the value; at 390 px each field is four stacked lines and the suggestion card is about 1,300 px tall, which pushes the form to about 1,850 px down the page. After pressing the button the focus goes to a message that says the suggestion is "below", and the owner scrolls through the card to act. | `receptionist-suggestion-he-390.png` (the form starts after the whole card). Consider showing "כתוב עכשיו" only when the Brain holds a value, or putting the three actions next to the heading on phone. Not a requirement. |

## Notes for the owner (Hebrew wording and tone; not requirements)

- The sidebar item is "הגדרות מזכירה" (brief wording), the page title is "הגדרות המזכירה" (with ה), and the browser tab is "הגדרות מזכירה – AI Business OS". Pick one form.
- The pill "הצעה רגילה" and the reply-length choice "רגיל" use the same word for two different ideas; "הצעה קבועה" or "הצעה כללית" might read clearer. Owner's call.
- Handoff hint ends "למי ההעברה מגיעה, זה יתווסף בהמשך": a promise of a later feature, in a field customers' handling depends on. Keep or drop.
- The empty fields show "לא מולא" as placeholder inside the input (existing pattern from T102); on the empty-brain screenshot it reads like a value. Existing, so only noted.
- "דברו עם סוכן ההקמה ונסו שוב" (no_interview) and the plural/gender forms ("אשרו, ערכו ואשרו, או דחו") are drafts to approve (retro P5 / Q4).

## Not verified (no live run, no screenshot in the evidence)

- The setup PREFERENCES card (`setup-screen.tsx`, `StepNote`) at 390 and in English: read from the code only (`basis-80` wrap, kit `Card` and `buttonVariants`), no screenshot.
- The mobile menu showing the new sidebar item, and the redirect `/details/preferences`: code and unit tests only.
- Widths between 768 and 1100 px (two columns start at `lg`, the viewport, not the main column's width): at 1024 px each column is about 340 px and the segmented control is about 280 px; I expect it fits but did not see it.
- Tab order and visible focus in a real browser (read from the kit: native radios and checkbox, one Tab stop for the segmented control, kit focus outline); the e2e spec covers focus after save, suggest, approve and reject, which I did not run.

Verdict: ready (0 blockers, 0 majors, 5 minors, 5 owner notes). The minors are worth one builder visit; none stops the merge.
