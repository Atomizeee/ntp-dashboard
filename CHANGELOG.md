# Changelog

## 0.3.3

- **Fixed: the globe on the sign-in page filled with one flat colour** when turned toward South America, the Atlantic and some other views. Land outlines that cross the edge of the globe (Africa and Eurasia, Antarctica, small islands near the edge) are now cut off at the horizon correctly. Checked against 264 views around the globe in a browser.

## 0.3.2

- **Turn the globe by hand.** On the sign-in page, drag the globe with a finger or the mouse to look around. It keeps turning for a moment after you let go. A round button appears to bring it back to the server's location, and a double-click does the same with a mouse. With "reduce motion" switched on in the system, it stops where you let go.

## 0.3.1

- **Sign-in page on phones.** The globe now fills the screen behind the clock, with the sign-in form as a glass card below it, so everything fits one screen and nothing needs scrolling. Held sideways, the form and globe sit side by side. Input fields are 16 px so iPhones no longer zoom in when you tap them.

## 0.3.0

- **Alerts.** Get a message when the server stops being healthy and when it recovers, by ntfy (phone push), a JSON webhook or email. A problem must last `NOTIFY_DELAY_S` (default 120 s) before anyone is told, so short wobbles stay quiet. Options for reminders, a minimum level and recovery messages. Test with `python -m app.notifytest` or the "send a test" link in the page footer. See `docs/alerts.md`.
- **Installable app (PWA).** The dashboard installs on Android, iOS and desktop with its own icon and full-screen window, and shows a short offline page when the server can't be reached. Live data is never cached. See `docs/mobile.md`.
- The manifest, service worker and icons are served without sign-in (the browser fetches them without the cookie). They contain nothing private.
- Tests: 97 (was 81).

## 0.2.0

- **NTP clients (chrony).** A new card lists the machines that use your server: address, last request, average interval, requests and dropped packets, with a filter, an active count and a history chart. It reads the data through a small optional agent (`agent/chrony-agent.py`) that runs on the NTP server, because chrony shows its client list only to local programs. See `docs/clients.md`.
- The agent also supplies the request counters for the "NTP clients served" panel, which stayed empty when the dashboard ran on another machine.
- `CLIENTS_VIEW=masked` hides the host part of client addresses and `count` hides the list completely.
- `python -m app.selftest` checks the agent, and `/api/raw` includes its output.
- **Sign-in page.** Set `AUTH_USER` and `AUTH_PASSWORD` (or `AUTH_PASSWORD_HASH`) and the dashboard shows a login page, keeps you signed in with a signed cookie and has a Sign out button. Passwords can be stored as an scrypt hash: `python -m app.passwd`. Repeated wrong passwords are slowed down (30 s, 60 s, 2 min … up to 15 min), sign-in forms from other websites are refused, and a changed password ends all sessions. The old `BASIC_AUTH_*` pop-up still works.
- **Login screen with a live globe.** The right half shows a globe with the satellites your receiver sees now and the server's UTC time to the millisecond, synchronised against the server (browser difference shown). Anyone can see this page, so the position is rounded to whole degrees; `LOGIN_PREVIEW=clock` shows only the clock, `off` shows nothing, and `HIDE_POSITION=true` also hides the globe.
- Sign-in works behind a reverse proxy that rewrites the Host header (the browser's own same-origin signal is trusted).
- `TRUST_PROXY=true` for use behind a reverse proxy (client address and HTTPS for the cookie).
- Not included yet: OpenID Connect (Authentik, Google) and TOTP. The session code is separate from the password check so they can be added.
- Land outline: Natural Earth (public domain).
- Tests: 81 (was 44).

## 0.1.1

- **Map follows the theme.** In dark mode the map is darkened, in light mode it stays light, and it switches live with the theme button or the operating system setting. `MAP_TILE_URL_DARK` can point to a real dark tile set.
- Fixed charts freezing for a moment when a value was almost constant (for example a nanosecond-level offset): the axis tick loop could run away.
- ntpd servers that list the undisciplined local clock (`127.127.1.x`, common on pfSense) are no longer shown as having a GPS or reference clock.
- Clearer headline when the reference clock is locked but gpsd is unreachable.
- Satellite data older than 60 seconds is no longer drawn after gpsd stops sending.
- The gpsd reader no longer stops for good after an unexpected message.
- NTP probes try IPv4 first, then one fallback address. Fixes public servers showing "no answer" on Docker hosts with IPv6 enabled but no working IPv6 route.
- `/api/raw` no longer aborts when one ntpd association does not answer, and a closed browser tab no longer logs a traceback.
- Tests: 44 (was 37).

## 0.1.0

First public release.

- Works with chrony, ntpd (NTP control protocol) and any NTP server (basic view).
- Optional GPS panels: satellite map, sky view, fix and PPS data.
- Public server cross-check and upstream health checks.
- Browser clock vs NTP clock comparison.
- History charts, event log, optional basic auth, position privacy controls.
- Docker images for amd64 and arm64.
