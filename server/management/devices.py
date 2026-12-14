from server.settings import load
from server.identity.administration import manage


def execute(a, parser):
    settings, path, _ = load(a.settings)
    if a.user not in settings["users"]:
        parser.error("Unknown user")
    for line in manage(path, a.user, a.action, getattr(a, "device", None)):
        print(line)
