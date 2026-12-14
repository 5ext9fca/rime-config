from server.api.application import application
from server.settings import load
from server.storage.schema import prepare


def create_app(settings_path=None):
    settings, path, scope_path = load(settings_path)
    prepare(path)
    return application(settings, path, scope_path)
