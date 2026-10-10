# Design notes

## Type

Both faces are rooted in Indian type design, part of the alakā story.

| Role | Face | Where it's set |
|---|---|---|
| Display: the wordmark, page and section headings, large figures | **Tiro Devanagari Hindi** (Tiro Typeworks, John Hudson and Fiona Ross), regular only | `--display` in `web/src/styles.css` |
| Everything else: navigation, labels, body text, tables, charts | **Anek Latin** (Ek Type, Mumbai), variable weight | `--sans` |

- Fonts are self-hosted through `@fontsource` because the CSP is `default-src 'self'`. Google Fonts would be blocked.
- Tiro comes in one weight, so `font-synthesis: none` stops the browser from faking bold. Hierarchy comes from size, not weight.
- Anek's tabular figures change only the digits, so `tabular-nums` is on for the whole page and money columns line up.
- The bank-connection page (`alaka/api/static/link.html`) sits outside the Vite build. It carries its own copies in `alaka/api/static/fonts/` (OFL licences included) and must be kept in step with `styles.css`.

History: Garamond, then Imbue with Young Serif, then Gloock with Schibsted Grotesk, then Martel with Anek Latin, then Tiro Devanagari Hindi with Anek Latin.

## Logo

The emblem (`web/src/assets/emblem.png`) is the line-art lotus from `alaka-icon.png`, cropped and scaled to 720px tall. It is
black lines on transparency, so the page uses it as a CSS mask and fills it from the tokens (`.emblem` in `styles.css`):
emerald by default, gold for ornament, a gold-foil gradient on the landing page. One file serves both themes. The engraving
turns to mush at favicon size, so the favicons use a filled silhouette of the emblem in gold on an emerald tile
(`web/src/assets/favicon.ico`, `favicon-32.png`, `apple-touch-icon.png`). The 16 px image is a heavier cut, thickened and
with the small holes filled, so it keeps its shape in a browser tab.

## Addresses

One page per address, and one way in:

| Address | Page |
|---|---|
| `/` | Home, the landing page (`web/src/pages/Landing.tsx`). Signed out its button says Sign in; signed in, Open alakā. |
| `/sign-in` | Sign in with Google. Already signed in: goes on to the app. |
| `/overview` | The dashboard. Cash flow, Wealth, Inbox (`/review`) and Settings sit beside it. |

Signed out, any app address goes to `/sign-in`, which remembers it. Google always returns people to `/` (the redirect
URL Supabase allows), so when sign-in starts the page to open afterwards is noted in this tab's sessionStorage, and `/`
forwards there once sign-in settles, or back to `/sign-in` if it failed. Signing out goes home. `/welcome`, the
landing page's old address, redirects to `/`. The installed app starts at `/overview`.

## Landing page

The landing page makes no API calls. Layout is an open ledger: text on the left page,
a screenshot of the Overview on the right page with the emblem as a watermark, a spine shadow between them. Below that,
"How it works" and a two-column "It can / It cannot" ledger. Screenshots of the page are in `docs/landing-page/`.

The Overview screenshots (`web/src/assets/overview-light.webp`, `overview-dark.webp`) show an invented household, never
real data. To retake them:

```bash
uv run python scripts/demo_db.py /tmp/alaka-demo.db
ALAKA_DATABASE_URL=sqlite:////tmp/alaka-demo.db ALAKA_USER_EMAIL=demo@example.com uv run alaka serve
```

Then run `npm run dev` in `web/` and capture `http://localhost:5173/` at 1280 × 800, 2× scale, once per theme, and save each
as a 1600 × 1000 WebP.
