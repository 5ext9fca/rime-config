"""Build the same six-stage plan for preview and live execution."""

from client.application.context import CycleContext
from client.config.paths import platform_key
from client.core.manifest import PHRASE, phrase_files
from client.core.plans import digest, workflow
from client.resources import policy, transaction
from client.storage.config_paths import safe_path


def plan_cycle(ctx: CycleContext, preview=False):
    dictionaries = ctx.scope["dictionaries"]
    remote = ctx.remote["enabled"]
    files = phrase_files(ctx.scope)
    recovery = transaction.pending(ctx.third_state)
    plan = workflow(
        platform_key(),
        remote=remote,
        configuration=bool(files),
        dictionaries=dictionaries["enabled"] and bool(dictionaries["names"]),
        store=bool(ctx.store),
        third_party=ctx.third_party["enabled"] or recovery,
        third_party_only=ctx.resources_only,
        automation=ctx.automation,
        resource_mode="check" if ctx.check else "adopt" if ctx.adopt else "full",
        native_backend=ctx.backend,
    )
    if not preview:
        return plan
    details = {item["id"]: item["details"] for item in plan["steps"]}
    details["third-party-refresh"].update(
        resources=policy.names(ctx.third_party),
        recovery=recovery,
        review=(ctx.third_state / "review.json").exists(),
    )
    if files and not ctx.resources_only:
        phrase = safe_path(ctx.target, PHRASE)
        details["remote-sync"]["phrase"] = dict(
            path=str(phrase),
            sha256=digest(phrase.read_bytes() if phrase.exists() else None),
        )
    if ctx.native and dictionaries["enabled"]:
        owner = "remote-sync" if remote else "dictionary-exchange"
        details[owner]["native_preview"] = ctx.native.preview(dictionaries["names"])
    return plan
