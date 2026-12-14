"""Adapt business outcomes to workflow stage results."""

import subprocess
import sys

from client.application.context import CycleContext
from client.native.outcome import NativeOutcome
from client.resources import policy as resources
from client.resources import transaction
from client.resources.policy import RefreshError
from client.resources import update
from client.transport.remote_errors import RemoteError


def personal_handlers(ctx: CycleContext, recovery_pending, force_remote, resolution):
    from client.sync.cloud import synchronize

    native = ctx.native
    if recovery_pending and native:
        native = NativeOutcome.deferred(
            "resource-recovery", ctx.scope["dictionaries"]["names"]
        )

    def rotate_token():
        from client.sync.token_refresh import refresh

        refresh(ctx.remote, ctx.device_config_path, ctx.state / "token")

    def run_remote():
        try:
            outcome = synchronize(
                ctx.remote,
                ctx.scope,
                ctx.target,
                ctx.sync_dir,
                ctx.device_id,
                ctx.state / "remote",
                rotate=rotate_token,
                dry_run=ctx.dry_run,
                force=force_remote,
                resolve=resolution,
                native=native,
            )
            status = (
                "blocked"
                if outcome == "blocked"
                else "skipped"
                if outcome in ("not-due", "disabled", "planned")
                else "success"
            )
            return {"status": status, "reason": outcome}
        except (RemoteError, BlockingIOError) as exc:
            print(str(exc), file=sys.stderr)
            return {"status": "failed", "reason": "remote-error"}

    def run_dictionaries():
        try:
            return exchange_dictionaries()
        except (RemoteError, OSError, ValueError, subprocess.SubprocessError) as exc:
            print("词典交换失败：" + str(exc), file=sys.stderr)
            return {"status": "failed", "reason": "dictionary-exchange-error"}

    def exchange_dictionaries():
        from client.sync.exchange import exchange

        from client.sync.binding import require_installation

        require_installation(ctx.target, ctx.device_id)
        outcome, _ = exchange(
            ctx.sync_dir,
            ctx.store,
            ctx.device_id,
            ctx.state / "dictionaries",
            ctx.dry_run,
            names=ctx.scope["dictionaries"]["names"],
            return_outcome=True,
            native=native,
        )
        return {
            "status": "deferred"
            if outcome.application.get("status") == "deferred"
            else "success",
            "reason": "dictionary-exchange-checked",
        }

    return {"remote-sync": run_remote, "dictionary-exchange": run_dictionaries}


def resource_handlers(ctx: CycleContext, force_refresh):
    from client.deployment.manager import deploy, observed_files
    from client.platforms.platform_execution import get_executor

    policy = ctx.automation["deployment"]
    observed = observed_files(ctx.scope["configuration"], policy, ctx.third_party)
    check, adopt = ctx.check, ctx.adopt

    def install():
        return deploy(
            ctx.target,
            observed,
            ctx.state / "deployment",
            policy,
            get_executor(),
            transaction=True,
        )

    recovery_pending = resume_resources(ctx, install)
    pending_resources = recovery_pending

    def run_third_party():
        nonlocal pending_resources
        if recovery_pending:
            return {"status": "blocked", "reason": "resource-recovery"}
        try:
            if not ctx.dry_run and ctx.third_party["enabled"]:
                result = update.update(
                    ctx.third_party,
                    ctx.target,
                    ctx.third_state,
                    get_executor(),
                    policy,
                    install,
                    force_refresh,
                    check,
                    adopt,
                )
                pending_resources = result in ("deferred", "waiting")
                if pending_resources and result != "waiting":
                    print("资源尚未应用，等待空闲、确认或重试。")
                return {
                    "status": "deferred" if pending_resources else "success",
                    "reason": result,
                }
            if ctx.dry_run:
                for n in resources.names(ctx.third_party):
                    print(
                        "resource",
                        n,
                        "exists"
                        if resources.resource(ctx.target, n).exists()
                        else "missing",
                    )
            return {"status": "success", "reason": "third-party-checked"}
        except (RefreshError, OSError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return {"status": "failed", "reason": "third-party-error"}

    def run_deployment():
        return deploy_observed(ctx, observed, pending_resources)

    return recovery_pending, {
        "third-party-refresh": run_third_party,
        "frontend-deploy": run_deployment,
    }


def cleanup_handlers(ctx: CycleContext):
    def run_log_cleanup():
        from client.maintenance.logs import clean

        if not ctx.dry_run:
            clean(ctx.state / "logs", ctx.automation["logs"])
        return {"status": "success", "reason": "managed-logs-retained"}

    def run_backup_cleanup():
        from client.maintenance.backup_retention import clean

        report = clean(ctx.state, ctx.automation["backups"], ctx.dry_run)
        for name in report["planned"]:
            print(
                ("backup-prune-plan" if ctx.dry_run else "backup-prune") + "\t" + name,
                flush=True,
            )
        return {
            "status": "deferred"
            if report["status"] == "busy" or report["skipped"]
            else "success",
            "reason": report["status"],
        }

    return {"log-cleanup": run_log_cleanup, "backup-cleanup": run_backup_cleanup}


def resume_resources(ctx, install):
    from client.platforms.platform_execution import get_executor

    policy = ctx.automation["deployment"]
    check = ctx.check
    recovery_pending = False
    if not ctx.dry_run and transaction.pending(ctx.third_state):
        if check:
            raise ValueError("请先恢复资源事务")
        try:
            transaction.resume(
                ctx.target,
                ctx.third_state,
                install,
                lambda: (
                    policy["enabled"]
                    and get_executor()
                    .observe_idle(policy["idle_seconds"])
                    .permits_maintenance
                ),
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print("资源恢复失败，保留备份和事务：" + str(exc), file=sys.stderr)
        recovery_pending = transaction.pending(ctx.third_state)
    return recovery_pending


def deploy_observed(ctx, observed, pending_resources):
    from client.deployment.manager import deploy
    from client.platforms.platform_execution import get_executor

    check = ctx.check
    if pending_resources:
        return {"status": "deferred", "reason": "resource-pending"}
    if check:
        return {"status": "skipped", "reason": "review-only"}
    names = observed
    try:
        outcome = deploy(
            ctx.target,
            names,
            ctx.state / "deployment",
            ctx.automation["deployment"],
            None if ctx.dry_run else get_executor(),
            ctx.dry_run,
        )
        return {
            "status": "deferred" if outcome == "deferred" else "success",
            "reason": outcome,
        }
    except (OSError, ValueError, subprocess.SubprocessError):
        print("自动重新部署失败，保留待部署状态并按周期重试。", file=sys.stderr)
        return {"status": "failed", "reason": "deployment-failed"}
