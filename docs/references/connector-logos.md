# Connector logos (Google Calendar, WhatsApp)

Last verified: 2026-12-17 (T329). The logos on the "חיבורים" cards are the brands' own files, served unchanged from
`apps/web/public/`. Download approved by the owner (2026-12-17); no account, nothing paid.

## Files

| Served as | Source | Taken from the pack | SHA-256 |
|---|---|---|---|
| `google-calendar.png` (64×64, shown at 32 px) | Google Workspace branding pack, linked from "Brand your internal communications with Google Workspace", <https://support.google.com/a/answer/9212588> (Drive file `18IjIi_3-1yqMRcBruNHgpSf0qAI0dN7M`) | `Google-Workspace-logos/Calendar/logo_calendar_2026q2_color_2x_web_32dp.png` | `00ddeb79618160d800ff610dc7ed374c3be6d48072bfa205913676ee68e0c053` |
| `whatsapp-glyph.svg` (shown at 32 px) | Meta, "WhatsApp brand assets and guidelines", <https://www.meta.com/brand/resources/whatsapp/whatsapp-brand/> (Logo pack, `WhatsApp-Brand-Resource-Center.zip`) | `Brand Resource Center Page Downloads/01_Glyph/01_Digital RGB/03_SVG/Digital_Glyph_Green_RGB_2026.svg` | `f7b1311db718533e671645f57cd94b92f0e006e61d7e6581a80675fc5a478fc4` |

The Calendar icon is a PNG: Google's pack has Calendar only as PNG (32, 48, 64 and 96 dp, 1x and 2x), and Google's
logo CDN (`gstatic.com/images/branding/productlogos/calendar_2026…`) serves PNG only. We use the 2x 32 dp file, so it is
sharp at 32 px on a high-density screen. Do not swap in an SVG from a third-party icon site: it is not official.

The WhatsApp SVG was read in full before it was committed: two `<path>` elements and one `fill: #25d366` style, no
script, no event handler, no external reference.

## Rules that apply

- **No change.** Google: do not remove, distort or alter any element of a brand feature. Meta: do not modify the
  logos in any way, including their colours or design, and do not combine them with other words or images. So the
  files are shown as they are, with `<img>`, and never recoloured by CSS or redrawn as an icon component.
- **Not the most prominent element.** Both brands say this. On the cards the logo is 32 px beside the heading; the
  card's heading and text carry it.
- **No implied partnership.** The logo names the service the salon connects; nothing says Google or Meta endorse us.
- **Only official files.** Meta: only the files from its brand resources site. Google: only its own pack.
- **Size.** Neither page we read states a minimum size for the Calendar icon or the WhatsApp glyph. Google ships the
  icon from 32 dp up, so 32 px is its smallest official size; we use 32 px for both.

## Not verified

- Meta's page asks visitors to accept its guidelines before the download; the pack's direct link answered without a
  sign-in. Meta may revoke permission to use its marks at any time.
- The Meta pack's URL is a signed CDN link that expires; download again from the page above.
