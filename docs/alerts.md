# Alerts

The dashboard can message you when the server stops being healthy and again when it recovers. Pick one or more channels. Nothing is sent until you set one.

An alert is sent when the status on the main banner stays at **warning or worse** for `NOTIFY_DELAY_S` seconds (default 120). Short wobbles are ignored. When the banner has been healthy for 30 seconds you get a "recovered" message. If the problem gets worse (warning to failure) you are told at once.

## Phone notifications with ntfy (easiest)

[ntfy](https://ntfy.sh) delivers push notifications to the free ntfy app for Android and iOS. You can use the public server or [host your own](https://docs.ntfy.sh/install/).

1. Install the ntfy app and subscribe to a topic with a long random name, for example `ntp-7f3k9x2m-alerts`. Anyone who knows the name of a topic on the public server can read it, so treat the name like a password, or use a self-hosted server with a token.
2. Add to `.env`:

```
NOTIFY_NTFY_URL=https://ntfy.sh/ntp-7f3k9x2m-alerts
#NOTIFY_NTFY_TOKEN=tk_...            # for a protected topic on your own server
NOTIFY_LINK=https://ntp.example.com  # tapping the notification opens this
```

3. Restart, then send a test: **Alerts: ntfy · send a test** at the bottom of the dashboard, or

```bash
docker compose run --rm ntp-dashboard python -m app.notifytest
```

## Webhook

A JSON `POST` for Home Assistant, n8n, Node-RED, or anything that accepts webhooks.

```
NOTIFY_WEBHOOK_URL=https://hooks.example.com/ntp
```

The body:

```json
{"server": "Rack GPS clock", "event": "problem", "level": "warn", "title": "Using network time, not GPS",
 "details": ["GPS fix: none"], "text": "Rack GPS clock: Problem: ...", "time": 1795965836}
```

`event` is `problem`, `recovered` or `test`. `level` is `warn`, `bad` or `ok`. `text` is ready to show as a message. Some chat tools want their own format (Slack uses `{"text": ...}`, which this body also satisfies. Discord needs `content`, so use an automation tool between them).

## Email

```
NOTIFY_SMTP_HOST=smtp.example.com
NOTIFY_SMTP_PORT=587
NOTIFY_SMTP_SECURITY=starttls     # starttls (587) | ssl (465) | none
NOTIFY_SMTP_USER=alerts@example.com
NOTIFY_SMTP_PASSWORD=...
NOTIFY_EMAIL_FROM=alerts@example.com
NOTIFY_EMAIL_TO=you@example.com
```

For Gmail use an [app password](https://myaccount.google.com/apppasswords), not your normal password.

## Tuning

| Setting | Default | Meaning |
|---|---|---|
| `NOTIFY_MIN_LEVEL` | `warn` | `bad` alerts only for failures and ignores warnings such as "using network time" |
| `NOTIFY_DELAY_S` | `120` | How long a problem must last before you are told |
| `NOTIFY_REPEAT_S` | `0` | Remind again every this many seconds while it is still broken. `0` means once |
| `NOTIFY_RECOVERY` | `true` | Send a message when it is healthy again |
| `NOTIFY_LINK` | empty | Address of this dashboard, added to messages |

## Good to know

- Alerts are sent by the dashboard itself. If the dashboard or its host is down, nothing is sent. For that, also watch `/healthz` with an outside uptime tool.
- Nothing is sent in the first 45 seconds after a start, while the first readings arrive.
- A failing channel never stops the others. The result of the last message is shown in the page's data (`/api/config`, field `alerts.last`) and in the log.
- Tokens and passwords in `.env` stay on the server. They are never sent to the browser.
- The test button needs a signed-in session, and is limited to three tests a minute.
