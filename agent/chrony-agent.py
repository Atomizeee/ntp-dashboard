#!/usr/bin/env python3
"""ntp-dashboard chrony agent

chrony only shows its client list ("chronyc clients") and request counters ("chronyc serverstats")
to programs running on the same machine. This small agent runs on the NTP server, runs exactly
those two commands, and hands the output to the dashboard over HTTP.

    sudo -u _chrony python3 chrony-agent.py --token "$(cat /etc/ntp-dashboard-agent.token)"

Safety:
  * Read-only. The two commands are fixed; nothing from a request is ever passed to a command.
  * A token is required (Authorization: Bearer <token>).
  * Only private network addresses may connect unless you list others with --allow.
  * Python standard library only, no dependencies.

The data contains the IP addresses of your NTP clients, and the link is plain HTTP:
keep it on your LAN and allow only the dashboard host in the firewall.
"""
import argparse
import hmac
import ipaddress
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = 1
CACHE_SECONDS = 5.0
MAX_BYTES = 1_000_000
COMMANDS = ("clients", "serverstats")  # the only commands this agent can ever run
_cache = {}
_cache_lock = threading.Lock()


def run_command(chronyc, name, timeout=8.0):
    """Run one fixed chronyc command. Returns {"ok", "csv", "error"}; cached for a few seconds."""
    assert name in COMMANDS
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(name)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
        try:
            p = subprocess.run([chronyc, "-n", "-c", name], capture_output=True, text=True, timeout=timeout)
            if p.returncode == 0:
                res = {"ok": True, "csv": p.stdout[:MAX_BYTES], "error": None}
            else:
                msg = (p.stdout.strip() or p.stderr.strip() or f"exit {p.returncode}").splitlines()[0]
                res = {"ok": False, "csv": "", "error": msg}
        except FileNotFoundError:
            res = {"ok": False, "csv": "", "error": f"{chronyc} not found"}
        except subprocess.TimeoutExpired:
            res = {"ok": False, "csv": "", "error": "chronyc timed out"}
        _cache[name] = (now, res)
        return res


def collect(chronyc):
    return {"agent": "ntp-dashboard-chrony-agent", "version": VERSION, "time": time.time(),
            **{name: run_command(chronyc, name) for name in COMMANDS}}


def parse_allow(text):
    nets = []
    for part in [p.strip() for p in (text or "").split(",") if p.strip()]:
        nets.append(ipaddress.ip_network(part, strict=False))
    return nets


def address_allowed(addr, nets):
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if nets:
        return any(ip in n for n in nets)
    return ip.is_private or ip.is_loopback or ip.is_link_local


def make_handler(token, chronyc, nets, verbose):
    expected = ("Bearer " + token).encode()

    class Handler(BaseHTTPRequestHandler):
        server_version = "ntp-dashboard-agent"

        def log_message(self, fmt, *args):
            if verbose:
                sys.stderr.write("%s - %s\n" % (self.client_address[0], fmt % args))

        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            who = self.client_address[0]
            if not address_allowed(who, nets):
                sys.stderr.write(f"refused {who}: address not allowed\n")
                return self._send(403, {"error": "forbidden"})
            given = (self.headers.get("Authorization") or "").encode()
            if not hmac.compare_digest(given, expected):
                sys.stderr.write(f"refused {who}: wrong or missing token\n")
                time.sleep(0.5)  # slows down guessing
                return self._send(401, {"error": "unauthorized"})
            if self.path.split("?")[0] != "/v1/status":
                return self._send(404, {"error": "not found"})
            self._send(200, collect(chronyc))

    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(description="Share chrony's client list with ntp-dashboard.")
    ap.add_argument("--bind", default=os.environ.get("AGENT_BIND", "0.0.0.0"), help="address to listen on (default 0.0.0.0)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("AGENT_PORT", "8124")), help="port (default 8124)")
    ap.add_argument("--token", default=os.environ.get("AGENT_TOKEN", ""), help="shared secret, at least 16 characters (or env AGENT_TOKEN)")
    ap.add_argument("--allow", default=os.environ.get("AGENT_ALLOW", ""),
                    help="comma separated IPs or networks that may connect (default: any private address)")
    ap.add_argument("--chronyc", default=os.environ.get("CHRONYC_BIN", "chronyc"), help="path to chronyc")
    ap.add_argument("--print", action="store_true", dest="print_once",
                    help="run the commands once, print the result and exit (for troubleshooting)")
    ap.add_argument("-v", "--verbose", action="store_true", help="log every request")
    a = ap.parse_args(argv)

    if a.print_once:
        print(json.dumps(collect(a.chronyc), indent=2))
        return 0
    if len(a.token) < 16:
        sys.exit("A token of at least 16 characters is required, for example:\n"
                 "  openssl rand -hex 16 > /etc/ntp-dashboard-agent.token\n"
                 "then start with --token \"$(cat /etc/ntp-dashboard-agent.token)\" or set AGENT_TOKEN.")
    try:
        nets = parse_allow(a.allow)
    except ValueError as e:
        sys.exit(f"--allow: {e}")
    srv = ThreadingHTTPServer((a.bind, a.port), make_handler(a.token, a.chronyc, nets, a.verbose))
    sys.stderr.write(f"chrony agent listening on {a.bind}:{a.port} "
                     f"({'allowed: ' + a.allow if a.allow else 'private addresses only'})\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
