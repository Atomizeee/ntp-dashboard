# Authentication

## Turn it on

```bash
docker compose run --rm ntp-dashboard python -m app.passwd
```

Paste the two lines it prints into `.env`, then restart:

```
AUTH_USER=admin
AUTH_PASSWORD_HASH=scrypt:16384:8:1:...
```

`AUTH_PASSWORD=...` also works but keeps the password readable in `.env`. If `AUTH_USER` or a password is set without the other, the dashboard refuses to start rather than run open.

| Setting | Default | Meaning |
|---|---|---|
| `AUTH_SESSION_HOURS` | 12 | How long a sign-in lasts |
| `AUTH_SECRET` | random | Signs the cookie. By default a key is created in `/data/session.key`, so keep `/data` as a volume or everyone signs in again after a restart |
| `AUTH_COOKIE_SECURE` | auto | `true` forces the Secure flag. `auto` sets it when `TRUST_PROXY=true` and the proxy says HTTPS |
| `TRUST_PROXY` | false | Behind a reverse proxy, use its `X-Forwarded-For` / `-Proto` |

## What it does

- Wrong passwords are slowed down per address: 5 free tries, then 30 s, 60 s, 2 min, up to 15 min.
- The cookie is signed, `HttpOnly` and `SameSite=Lax`. Changing the user or password ends all sessions.
- Sign-in and sign-out forms from other websites are refused.
- Only the login page, its files and `/healthz` are open. Everything else, including the API, needs a session.

## The login page is public

The globe, satellites and clock on the sign-in page can be seen by anyone who can reach the dashboard. What they get: sync status, stratum and offset, the satellites and your position **rounded to whole degrees** (about 100 km). Satellite positions are calculated from that rounded point, so the exact location cannot be worked back out. No addresses, source names or client lists.

`LOGIN_PREVIEW=clock` shows only the clock. `LOGIN_PREVIEW=off` shows only the form. `HIDE_POSITION=true` also removes the globe.

## Use it over the internet

The dashboard speaks plain HTTP. Put a reverse proxy with TLS in front (Caddy, nginx, Traefik), set `TRUST_PROXY=true`, and make sure the proxy sets `X-Forwarded-For` and `X-Forwarded-Proto`. Without TLS the password crosses the network readable.

## Not built yet

OpenID Connect (Authentik, Google) and TOTP. Signing in is split so it can be added: a new method only has to decide who the user is and then issue the same session cookie.
