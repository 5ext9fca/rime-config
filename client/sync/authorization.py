from client.core.manifest import PHRASE
from client.sync.journal import check_revision
from client.transport.remote_errors import RemoteError


def fetch_authorized(config, transport, device, names, files, baseline, pending):
    remote = transport(config, "GET")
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
        and config.get("auto_expand_dictionaries")
        and allowed["dictionaries"]["enabled"]
        and not set(names) <= set(allowed["dictionaries"]["names"])
    ):
        expansion = dict(
            config, url=config["url"].removesuffix("/state") + "/scope/dictionaries"
        )
        transport(expansion, "POST", {"names": names})
        remote = transport(config, "GET")
        if remote["device"] != device or any(
            x and remote["user"] != x["user"] for x in (baseline, pending)
        ):
            raise RemoteError("Identity changed during scope expansion")
        check_revision(remote, baseline, pending)
        allowed = remote["scope"]
    if set(allowed["configuration"]["files"]) - {PHRASE} or set(
        remote["configuration"]
    ) - {PHRASE}:
        raise RemoteError("服务端配置超出授权范围")
    if files and (
        not allowed["configuration"]["enabled"]
        or not set(files) <= set(allowed["configuration"]["files"])
    ):
        raise RemoteError("服务端未授权自定义短语")
    if names and (
        not allowed["dictionaries"]["enabled"]
        or not set(names) <= set(allowed["dictionaries"]["names"])
    ):
        missing = sorted(set(names) - set(allowed["dictionaries"]["names"]))
        raise RemoteError(
            "客户端词典范围超出服务端清单，请启用并对齐服务端范围: "
            + ", ".join(missing)
        )
    return remote
