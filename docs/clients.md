# See which clients use your server (chrony)

The **NTP clients** card lists every machine that has asked your chrony server for the time: its address, when it last asked, how often, and how many requests it made. It also fills the **NTP clients served** panel (requests per second, dropped packets).

## Why a small agent is needed

chrony shows this information only to programs running on the server itself. Over the network, and even from the same machine through UDP, `chronyc clients` and `chronyc serverstats` answer `501 Not authorised`. They are allowed only through chrony's local Unix socket.

So a tiny helper, `agent/chrony-agent.py`, runs on the NTP server. It runs exactly those two commands locally and hands the output to the dashboard over HTTP. It is read-only, uses the Python standard library only, needs a token, and accepts connections from private addresses only unless you say otherwise.

```
dashboard  --HTTP + token-->  agent  --local socket-->  chronyd
```

## 1. Install the agent on the NTP server

Find out which user runs chrony (`_chrony` on Debian and Proxmox, `chrony` on most others):

```bash
ps -o user= -C chronyd | head -1
```

Download the agent and create its settings:

```bash
sudo mkdir -p /opt/ntp-dashboard-agent
sudo curl -fsSL -o /opt/ntp-dashboard-agent/chrony-agent.py \
  https://raw.githubusercontent.com/Atomizeee/ntp-dashboard/main/agent/chrony-agent.py

echo "AGENT_TOKEN=$(openssl rand -hex 16)" | sudo tee /etc/ntp-dashboard-agent.env
echo "AGENT_ALLOW=192.168.1.20" | sudo tee -a /etc/ntp-dashboard-agent.env   # the dashboard host
sudo chmod 600 /etc/ntp-dashboard-agent.env
sudo cat /etc/ntp-dashboard-agent.env                                         # note the token
```

`AGENT_ALLOW` takes IP addresses or networks, separated by commas. Leave it out to allow any private address.

Check that the commands work before starting the service (replace `_chrony` with your chrony user):

```bash
sudo -u _chrony python3 /opt/ntp-dashboard-agent/chrony-agent.py --print
```

You should see JSON with `"ok": true` for `clients` and `serverstats`. If you see `501 Not authorised`, the user is not root or the chrony user.

## 2. Run it as a service

Create `/etc/systemd/system/ntp-dashboard-agent.service`:

```ini
[Unit]
Description=ntp-dashboard chrony agent
After=chrony.service

[Service]
User=_chrony
EnvironmentFile=/etc/ntp-dashboard-agent.env
ExecStart=/usr/bin/python3 /opt/ntp-dashboard-agent/chrony-agent.py
Restart=on-failure
NoNewPrivileges=true
ProtectHome=true
PrivateTmp=true
ProtectSystem=full

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ntp-dashboard-agent
sudo systemctl status ntp-dashboard-agent
```

Allow **TCP 8124** from the dashboard host only in the server's firewall. The port can be changed with `AGENT_PORT=` in the settings file.

## 3. Point the dashboard at it

Add to the dashboard's `.env`, then `docker compose up -d`:

```env
AGENT_URL=http://192.168.1.10:8124
AGENT_TOKEN=<the token from the settings file>
```

Check the whole chain:

```bash
docker compose run --rm ntp-dashboard python -m app.selftest
```

Expected line: `[ OK ] agent  8 NTP client(s) seen, request counters ok`.

## Privacy

The list shows the addresses of your clients. For a dashboard other people can open, set one of:

| `CLIENTS_VIEW` | Result |
|---|---|
| `full` (default) | Full addresses |
| `masked` | Host part hidden: `192.168.1.x` |
| `count` | Only the counts, no addresses |

The link between the dashboard and the agent is plain HTTP, so keep it inside your network and allow only the dashboard host, as above.

## Notes

- **Counts start when chrony starts.** A restart resets them.
- **chrony forgets old clients.** It keeps a limited log in memory, controlled by `clientloglimit` in `chrony.conf`. On a busy server, raise it if clients disappear from the list sooner than you expect.
- **Active** means a request in the last 10 minutes. Clients that poll every 17 minutes show as idle between requests.
- **Interval** is chrony's average time between requests from that client.
- Clients using a very slow poll, or a one-time `ntpdate`, appear once and then go idle.
- Only chrony is supported. ntpd keeps a similar list, but it is not read yet.

## Troubleshooting

| What you see | Cause and fix |
|---|---|
| `agent not reachable` | Wrong `AGENT_URL`, agent not running (`systemctl status ntp-dashboard-agent`), or the firewall blocks TCP 8124 |
| `agent refused: wrong token` | `AGENT_TOKEN` differs from the one in `/etc/ntp-dashboard-agent.env` |
| `agent refused: this dashboard's address is not allowed` | Add the dashboard host to `AGENT_ALLOW`. From a Docker container the source address is the Docker host's address |
| `chronyc clients failed: 501 Not authorised` | The service user is not root or the chrony user. Fix `User=` in the unit file |
| `chronyc not found` | Install chrony's command line tool on the server, or set `CHRONYC_BIN` in the settings file |
| List is empty | No client has used the server since chrony started |
| Agent log shows `refused ...` | Normal for blocked addresses or wrong tokens. Read it with `journalctl -u ntp-dashboard-agent` |

`/api/raw` on the dashboard shows exactly what the agent returned.
