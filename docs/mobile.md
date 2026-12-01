# Phone and tablet

The dashboard installs as an app on Android, iOS and desktop browsers. There is no app store involved: it is the same web page with an icon and a full-screen window.

## Install

**Android (Chrome):** open the dashboard, menu (⋮), **Install app** (or **Add to Home screen**).

**iPhone and iPad (Safari):** open the dashboard, Share button, **Add to Home Screen**.

**Desktop (Chrome, Edge):** the install icon at the right end of the address bar.

If the install option does not appear, the page is probably served over plain `http://` from another machine. Browsers only offer installation on a secure origin: `https://`, or `localhost`. Put the dashboard behind a reverse proxy with TLS (see [Authentication](authentication.md#use-it-over-the-internet)).

## What the app does

- It opens in its own window with the dashboard's icon, and shows the sign-in page first when sign-in is on.
- When the dashboard can't be reached (no connection, VPN off, server down) it shows a short "Can't reach the dashboard" page with a retry button, instead of the browser's error page.
- Live readings are never stored on the phone. What you see is always current, or an error.

## Notifications on the phone

The app itself doesn't send push notifications. Use [alerts](alerts.md) with ntfy: its app delivers push notifications on both Android and iOS, and works even when the dashboard page is closed.

## Native apps

There are no App Store or Play Store apps. The installable web app covers what they would do, without yearly fees or store reviews.
