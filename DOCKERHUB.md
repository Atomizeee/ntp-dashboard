# NTP Dashboard

A self-hosted, one-page web dashboard for **any NTP server**: a GPS/PPS-disciplined chrony box, a Proxmox host syncing to a pool, a pfSense or OPNsense firewall, or any Linux server running chrony or ntpd.

![Dashboard](https://raw.githubusercontent.com/<you>/ntp-dashboard/main/docs/screenshot-gps.png)

## What it shows

- Plain-language status: "Locked to GPS", "Synchronised to network time", "Not synchronised", with pass/warn/fail checks
- Accuracy: offset, jitter, maximum error, root delay, frequency error
- Latency to the server: round trip, jitter, packet loss
- Your browser's clock compared with the NTP server
- Cross-check against public servers (Cloudflare and Google by default)
- Optional GPS panels: satellite map, sky view, fix and PPS data
- History from 1 hour to 7 days, source table, event log

Works with chrony (full detail), ntpd (full detail) and any other NTP server (basic view).

## Run it

`docker-compose.yml`:

```yaml
services:
  ntp-dashboard:
    image: <dockerhub-user>/ntp-dashboard:latest
    container_name: ntp-dashboard
    restart: unless-stopped
    init: true
    env_file: .env
    ports:
      - "8080:8080"
    volumes:
      - ntp-dashboard-data:/data
    read_only: true
    tmpfs:
      - /tmp
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true

volumes:
  ntp-dashboard-data:
```

`.env`:

```env
SERVER_NAME=Home NTP server
SERVER_HOST=192.168.1.10
```

```bash
docker compose up -d
```

Open `http://<docker-host>:8080`. Running on the same machine as the NTP server? Use `network_mode: host` instead of `ports:`, set `SERVER_HOST=127.0.0.1` and add `PORT=8080` to `.env`.

Or with plain `docker run`:

```bash
docker run -d --name ntp-dashboard --restart unless-stopped \
  -p 8080:8080 -e SERVER_HOST=192.168.1.10 \
  -v ntp-dashboard-data:/data <dockerhub-user>/ntp-dashboard:latest
```

## Main settings

| Variable | Default | Meaning |
|---|---|---|
| `SERVER_HOST` | `127.0.0.1` | NTP server to monitor |
| `SERVER_TYPE` | `auto` | `auto`, `chrony`, `ntpd` or `probe` |
| `GPSD_ENABLED` | `auto` | Show GPS panels when gpsd answers |
| `REFERENCE_SERVERS` | `time.cloudflare.com,time.google.com` | Public servers for the cross-check, empty to disable |
| `AUTH_USER` + `AUTH_PASSWORD_HASH` | off | Sign-in page. Make a hash: `docker run --rm -it <dockerhub-user>/ntp-dashboard python -m app.passwd` |
| `NOTIFY_NTFY_URL` | off | Phone alerts through ntfy (also `NOTIFY_WEBHOOK_URL`, email) |
| `TRUST_PROXY` | `false` | Set to `true` behind a reverse proxy |

All settings, server preparation guides (chrony, pfSense, GPS) and troubleshooting are in the [full documentation](https://github.com/<you>/ntp-dashboard#readme).

## Tags

`latest` is the newest release. Version tags such as `0.1.0` and `0.1` are also available. Images are built for `linux/amd64` and `linux/arm64`.

Source code and issues: https://github.com/<you>/ntp-dashboard. Licensed under MIT.
