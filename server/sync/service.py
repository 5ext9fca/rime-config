from server.identity.authentication import require
from server.shared import phrase_files, protocol
from server.storage.database import transaction
from server.storage import repository
from server.sync import scope as authorization
from server.sync.patch import apply


def transact(settings, path, scope_path, token, patch=None):
    with transaction(path, write=patch is not None) as db:
        device, _ = require(db, settings["users"], token)
        user = device["user"]
        scope = authorization.effective(db, user, settings, scope_path)
        names = (
            set(scope["dictionaries"]["names"])
            if scope["dictionaries"]["enabled"]
            else set()
        )
        configs = set(phrase_files(scope))
        revision, state = repository.read(db, user)
        if patch is not None:
            config, values = apply(
                state, revision, device, patch, configs, names, settings
            )
            if config or values:
                revision += 1
                repository.write(
                    db,
                    user,
                    revision,
                    config,
                    {device["device"]: values} if values else {},
                )
        return protocol.state_response(device, revision, scope, state, configs, names)
