# Installable app (PWA)

alakā can be added to a phone's home screen or installed on a computer, and it then opens in its own window like an app.

## Installing
- **iPhone / iPad (Safari):** Share, then Add to Home Screen.
- **Android (Chrome):** the menu, then Install app (or the prompt Chrome shows).
- **Mac / PC (Chrome or Edge):** the install icon at the right of the address bar.

The installed app opens at `/overview` (or the sign-in page, then the overview, if signed out).
Pressing and holding the installed icon offers shortcuts to Inbox, Cash flow and Wealth (Android and desktop).

## What is stored on the device
The service worker (`web/public/sw.js`) caches **only the app's own code**: the page shell (`index.html`) and Vite's
fingerprinted files under `/assets/` (scripts, styles, fonts, images).

It **never caches**: anything under `/api/` (every balance, transaction and name), `/link` and `/oauth-return` (bank
linking), `/static/`, or any request to another site (Supabase sign-in, Google, Plaid). Those always go to the network.
So nothing about anyone's money is ever written to the device by the service worker, and signing out leaves nothing
behind for the next person.

Offline, the app still opens, shows its navigation, and says "You're offline" instead of figures. It loads them as soon
as the connection is back.

## Updates
Pages are fetched from the network first, so a new deploy shows on the next open. The cached shell is used only when
offline. The worker itself is served with `Cache-Control: no-cache` (`vercel.json`, and `alaka/api/spa.py` locally), so
browsers pick up a new one at once. Bump `VERSION` in `sw.js` only if the caching rules change: that clears the old caches.

## Files
| File | Purpose |
|---|---|
| `web/public/manifest.webmanifest` | Name, colours, icons, shortcuts |
| `web/public/icons/` | 192 and 512 px icons, plus a maskable 512 px icon (emblem inside Android's safe zone) |
| `web/public/sw.js` | The service worker described above |
| `web/src/main.tsx` | Registers the worker, production builds only |

## Known limits
- Google sign-in from the iPhone home-screen app has not been tried on a real device yet. If it misbehaves, signing
  in once in Safari first is the workaround.
- The service worker is registered only in production builds, so `npm run dev` behaves as before.
