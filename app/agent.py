"""Client for the optional chrony agent (agent/chrony-agent.py) that runs on the NTP server.

chrony shows its client list and request counters only to local programs, so a small agent on the
server runs `chronyc clients` and `chronyc serverstats` and shares the output over HTTP.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional

from .chrony import ChronyError, parse_clients, parse_serverstats


class AgentError(Exception):
    pass


def fetch_raw(url: str, token: str, timeout: float = 6.0) -> dict:
    req = urllib.request.Request(url.rstrip("/") + "/v1/status", headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(2_000_000)
    except urllib.error.HTTPError as e:
        hint = {401: "wrong token", 403: "this dashboard's address is not allowed (see --allow)"}.get(e.code, f"HTTP {e.code}")
        raise AgentError(f"agent refused: {hint}")
    except (urllib.error.URLError, OSError) as e:
        raise AgentError(f"agent not reachable: {getattr(e, 'reason', e)}")
    try:
        data = json.loads(body)
    except ValueError:
        raise AgentError("agent returned something that is not JSON (wrong URL?)")
    if not isinstance(data, dict) or data.get("agent") != "ntp-dashboard-chrony-agent":
        raise AgentError("that address is not an ntp-dashboard chrony agent")
    return data


def fetch(url: str, token: str, timeout: float = 6.0) -> dict:
    """{'clients': [...] or None, 'serverstats': {...} or None, 'errors': {...}}"""
    data = fetch_raw(url, token, timeout)
    out: dict = {"clients": None, "serverstats": None, "errors": {}, "time": data.get("time")}
    for key, parser in (("clients", parse_clients), ("serverstats", parse_serverstats)):
        part = data.get(key) or {}
        if not part.get("ok"):
            out["errors"][key] = part.get("error") or "no data"
            continue
        try:
            out[key] = parser(part.get("csv", ""))
        except (ChronyError, ValueError) as e:
            out["errors"][key] = str(e)
    return out
