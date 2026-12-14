"""Remote protocol errors shared by transport and orchestration."""


class RemoteError(RuntimeError):
    pass


class RevisionChanged(RemoteError):
    pass


class ProtocolError(RemoteError):
    pass


class VersionError(RemoteError):
    pass


class RegistrationConflict(RemoteError):
    pass


class RotationConflict(RemoteError):
    pass


class AuthenticationError(RemoteError):
    pass


class ScopeError(RemoteError):
    pass


class SizeLimitError(RemoteError):
    pass


class RateLimitError(RemoteError):
    pass


class ServiceUnavailable(RemoteError):
    pass
