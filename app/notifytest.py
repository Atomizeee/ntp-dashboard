"""Send one test alert on every configured channel and say what happened.

    docker compose run --rm ntp-dashboard python -m app.notifytest
"""
import sys

from .config import Config
from .notify import Sender


def main() -> int:
    cfg = Config.from_env()
    sender = Sender(cfg)
    if not sender.channels:
        print("No alert channel is set. Set NOTIFY_NTFY_URL, NOTIFY_WEBHOOK_URL or NOTIFY_SMTP_HOST + NOTIFY_EMAIL_TO.")
        return 2
    results = sender.deliver({"kind": "test", "level": "ok", "title": "This is a test alert", "details": [], "since_s": 0})
    for ch, r in results.items():
        print(f"{ch:8} {r}")
    return 0 if all(r == "ok" for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
