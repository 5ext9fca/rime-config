from client.resources.policy import RefreshError
from client.resources.state import read, write


def review_candidate(plan, target, pending, consent, review, receipt, check, adopt):
    if check:
        pending.unlink(missing_ok=True)
        consent.unlink(missing_ok=True)
    if adopt:
        if read(review) != plan:
            raise ValueError("检查后资源已变化，请重新检查")
        write(consent, plan)
    approved = read(consent) == plan
    old = read(receipt)
    trusted = old.get("files", {}) if old.get("target") == str(target) else {}
    changes = [n for n, v in plan["files"].items() if plan["before"][n] != v]
    conflicts = [
        n
        for n in changes
        if plan["before"][n] is not None and trusted.get(n) != plan["before"][n]
    ]
    if check or conflicts:
        for n in changes:
            print("待接管" if n in conflicts else "更新", n)
        if check:
            write(review, plan)
            return changes
        if not approved:
            raise RefreshError(
                "请先运行 rime-sync resources check，再运行 rime-sync resources adopt"
            )

    return changes
