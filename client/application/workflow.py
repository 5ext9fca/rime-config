"""Compose one cycle. No business state or platform-specific decisions live here."""

import json

from client.application.context import observe
from client.application.execution import execute_workflow
from client.application.planning import plan_cycle
from client.application.stages import (
    cleanup_handlers,
    personal_handlers,
    resource_handlers,
)
from client.core.plans import dumps
from client.storage.config_paths import safe_path
from client.storage.filesystem import atomic_write


def run_cycle(
    args,
    target,
    state,
    device_config_path,
    force_refresh,
    force_remote,
    resolution,
    *,
    logging=None,
):
    ctx = observe(args, target, state, device_config_path)
    if logging:
        logging(ctx.automation["logs"])
    plan = plan_cycle(ctx, preview=args.plan_json)
    if args.plan_json:
        print(dumps(plan))
        return 0

    def prepare():
        if ctx.native and not ctx.dry_run:
            if ctx.native.prepare(False) != ctx.scope:
                raise ValueError("原生同步范围变化，请重新生成本轮计划")
        pending, resources = resource_handlers(ctx, force_refresh)
        return {
            **personal_handlers(ctx, pending, force_remote, resolution),
            **resources,
            **cleanup_handlers(ctx),
        }

    if not args.dry_run:
        atomic_write(safe_path(state, "workflow-plan.json"), dumps(plan).encode())

    def publish(report):
        atomic_write(
            safe_path(state, "workflow-result.json"),
            json.dumps(report, ensure_ascii=False, indent=2).encode(),
        )

    result = execute_workflow(
        plan, prepare=prepare, publish=None if ctx.dry_run else publish
    )
    if (
        not ctx.remote["enabled"]
        and not ctx.resources_only
        and ctx.scope["dictionaries"]["enabled"]
        and ctx.scope["dictionaries"]["names"]
        and not ctx.store
    ):
        print(
            "个人词典范围已启用，但未配置服务端或 --dictionary-store；本轮不交换或应用个人词典。",
            flush=True,
        )
    ok = not any(s["status"] in ("failed", "blocked") for s in result["steps"])
    return 0 if ok else 1
