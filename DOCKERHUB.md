# NTP Dashboard

A self-hosted, one-page web dashboard for **any NTP server**: a GPS/PPS-disciplined chrony box, a Proxmox host syncing to a pool, a pfSense or OPNsense firewall, or any Linux server running chrony or ntpd.

!\[Dashboard](https://raw.githubusercontent.com/atomizeee/ntp-dashboard/main/docs/screenshot-gps.png)

## What it shows

* Plain-language status: "Locked to GPS", "Synchronised to network time", "Not synchronised", with pass/warn/fail checks
* Accuracy: offset, jitter, maximum error, root delay, frequency error
* Latency to the server: round trip, jitter, packet loss
* Your browser's clock compared with the NTP server
* Cross-check against public servers (Cloudflare and Google by default)
* Optional GPS panels: satellite map, sky view, fix and PPS data
* History from 1 hour to 7 days, source table, event log

Works with chrony (full detail), ntpd (full detail) and any other NTP server (basic view).

## Run it

`docker-compose.yml`:

```yaml
services:
  ntp-dashboard:
    image: <dockerhub-user>/ntp-dashboard:latest
    container\\\_name: ntp-dashboard
    restart: unless-stopped
    init: true
    env\\\_file: .env
    ports:
      - "8080:8080"
    volumes:
      - ntp-dashboard-data:/data
    read\\\_only: true
    tmpfs:
      - /tmp
    cap\\\_drop:
      - ALL
    security\\\_opt:
      - no-new-privileges:true

volumes:
  ntp-dashboard-data:
```

`.env`:

```env
SERVER\\\_NAME=Home NTP server
SERVER\\\_HOST=192.168.1.10
```

```bash
docker compose up -d
```

Open `http://<docker-host>:8080`. Running on the same machine as the NTP server? Use `network\\\_mode: host` instead of `ports:`, set `SERVER\\\_HOST=127.0.0.1` and add `PORT=8080` to `.env`.

Or with plain `docker run`:

```bash
docker run -d --name ntp-dashboard --restart unless-stopped \\\\
  -p 8080:8080 -e SERVER\\\_HOST=192.168.1.10 \\\\
  -v ntp-dashboard-data:/data <dockerhub-user>/ntp-dashboard:latest
```

## Main settings

|Variable|Default|Meaning|
|-|-|-|
|`SERVER\\\_HOST`|`127.0.0.1`|NTP server to monitor|
|`SERVER\\\_TYPE`|`auto`|`auto`, `chrony`, `ntpd` or `probe`|
|`GPSD\\\_ENABLED`|`auto`|Show GPS panels when gpsd answers|
|`REFERENCE\\\_SERVERS`|`time.cloudflare.com,time.google.com`|Public servers for the cross-check, empty to disable|
|`BASIC\\\_AUTH\\\_USER` / `BASIC\\\_AUTH\\\_PASS`|off|Password-protect the page|

All settings, server preparation guides (chrony, pfSense, GPS) and troubleshooting are in the [full documentation](https://github.com/<you>/ntp-dashboard#readme).

## Tags

`latest` is the newest release. Version tags such as `0.1.0` and `0.1` are also available. Images are built for `linux/amd64` and `linux/arm64`.

Source code and issues: https://github.com/atomizeee/ntp-dashboard. Licensed under MIT.

