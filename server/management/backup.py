import json
import signal
import threading

from server.backup.scheduler import healthy
from server.backup.service import tick


def execute(args, parser):
    once = args.action == "run"
    health = args.action == "health"
    if args.poll_seconds < 1 or (args.force and not once):
        parser.error("--force requires backup run; poll interval must be positive")
    if health:
        try:
            return 0 if healthy(args.settings, args.poll_seconds) else 1
        except (OSError, ValueError, KeyError):
            return 1
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        try:
            result = tick(args.settings, args.force)
            if once or result["status"] == "success":
                print(json.dumps(result), flush=True)
            if once:
                return 0
        except Exception as exc:  # noqa: BLE001 - redact failures and retry on the next poll
            print(
                json.dumps({"status": "failed", "error_type": type(exc).__name__}),
                flush=True,
            )
            if once:
                return 1
        stop.wait(args.poll_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit("请使用 python -m server --help")
