"""Validate full-sync evidence before allowing snapshot publication."""


def native_receipt(value, expected):
    if not isinstance(value, dict):
        raise ValueError("原生回执不是对象")
    if value.get("status") == "deferred":
        return value
    names = value.get("names")
    if (
        value.get("status") != "success"
        or not isinstance(names, list)
        or not all(isinstance(n, str) for n in names)
        or len(names) != len(expected)
        or set(names) != set(expected)
    ):
        raise ValueError("原生命令未提供本轮全部词典完成凭据")
    return value
