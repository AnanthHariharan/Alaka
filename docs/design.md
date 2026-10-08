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
