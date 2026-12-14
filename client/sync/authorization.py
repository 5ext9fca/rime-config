from client.sync.journal import check_revision
from client.transport.remote_errors import RemoteError, ScopeError


def fetch_authorized(api, device, names, files, baseline, pending):
    remote = api.get_state()
    if remote["device"] != device:
        raise RemoteError("服务端令牌绑定的 device 与 --device-id 不一致")
    if pending and pending.get("user") != remote["user"]:
        raise RemoteError("未完成提交属于其他用户，请使用独立状态目录")
    if baseline and remote["user"] != baseline["user"]:
        raise RemoteError("服务端用户已变化，请使用独立状态目录")
    check_revision(remote, baseline, pending)
    allowed = remote["scope"]
    if (
        names
        and api.config.get("auto_expand_dictionaries")
        and allowed["dictionaries"]["enabled"]
        and not set(names) <= set(allowed["dictionaries"]["names"])
    ):
        api.expand_dictionaries(names)
        previous = remote
        remote = api.get_state()
        if remote["device"] != device or remote["user"] != previous["user"]:
            raise RemoteError("扩展词典范围后服务端身份变化")
        check_revision(remote, previous, pending)
        allowed = remote["scope"]
    if files and (
        not allowed["configuration"]["enabled"]
        or not set(files) <= set(allowed["configuration"]["files"])
    ):
        raise ScopeError("服务端未授权自定义短语")
    if names and (
        not allowed["dictionaries"]["enabled"]
        or not set(names) <= set(allowed["dictionaries"]["names"])
    ):
        missing = sorted(set(names) - set(allowed["dictionaries"]["names"]))
        raise ScopeError(
            "客户端词典范围超出服务端清单，请启用并对齐服务端范围: "
            + ", ".join(missing)
        )
    return remote
