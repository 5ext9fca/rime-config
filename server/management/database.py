import json
from server.settings import load
from server.storage.migration import run


def execute(args, parser):
    _, path, _ = load(args.settings)
    target = {"status": None, "migrate": 1, "rollback": 0}[args.action]
    print(json.dumps(run(path, args.settings, target, args.dry_run)))
