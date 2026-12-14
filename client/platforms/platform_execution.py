"""Platform effects behind explicit adapters; never execute serialized plans."""

import json
import os
import subprocess


class PlatformExecutor:
    def __init__(self, platform, idle_provider=None):
        self.platform = platform
        from client.maintenance.idle import IdleProvider

        self.idle_provider = (
            idle_provider if idle_provider is not None else IdleProvider(platform)
        )

    def observe_idle(self, threshold, delegated=False):
        if delegated:
            import time

            from client.maintenance.idle import Observation

            return Observation(
                "delegated", "external-wrapper", time.monotonic(), "wrapper-must-check"
            )
        return self.idle_provider.observe(threshold)

    def close(self):
        self.idle_provider.close()

    def run_wrapper(
        self, *, argv, target, sync_dir, device, names, session, idle_seconds
    ):
        from client.storage.snapshots import checked

        receipt = session / "receipt.json"
        env = dict(
            os.environ,
            RIME_SYNC_RECEIPT=str(receipt),
            RIME_USER_DIR=str(target),
            RIME_SYNC_DIR=str(sync_dir),
            RIME_INSTALLATION_ID=device,
            RIME_SYNC_DICTIONARIES=json.dumps(sorted(names)),
            RIME_SYNC_IDLE_SECONDS=str(idle_seconds),
        )
        subprocess.run(argv, check=True, timeout=240, env=env)
        evidence = json.loads(checked(receipt).read_text(encoding="utf-8"))
        from client.core.receipts import native_receipt

        return native_receipt(evidence, names)

    def deploy(self, target, policy, session, immediate=False):
        from client.platforms.deploy import execute_platform

        provider = self.idle_provider
        if immediate:
            import time

            from client.maintenance.idle import Observation

            class ManualDeployment:
                def observe(self, threshold):
                    return Observation(
                        "idle",
                        "explicit-deploy-now",
                        time.monotonic(),
                        "manual-request",
                    )

            provider = ManualDeployment()
            policy = dict(policy, idle_seconds=0)
        return execute_platform(self.platform, target, policy, session, provider)


class UnixExecutor(PlatformExecutor):
    def native(
        self, *, argv, deployer, target, sync_dir, device, names, session, idle_seconds
    ):
        if deployer:
            raise ValueError("小狼毫原生入口只能在 Windows 执行")
        if argv is None:
            from client.platforms.builtin_native import run

            return run(
                self.platform,
                target,
                sync_dir,
                device,
                names,
                session,
                idle_seconds,
                idle_provider=self.idle_provider,
            )
        return self.run_wrapper(
            argv=argv,
            target=target,
            sync_dir=sync_dir,
            device=device,
            names=names,
            session=session,
            idle_seconds=idle_seconds,
        )

    def service(self, action, args, script, target=None):
        from client.services.unix_service import manage_unix

        return manage_unix(
            action,
            args,
            script,
            target,
            "Darwin" if self.platform == "macos" else "Linux",
        )


class WindowsExecutor(PlatformExecutor):
    def __init__(self):
        super().__init__("windows")

    def native(self, **context):
        if context["deployer"]:
            from client.platforms.windows.weasel_sync import run

            return run(
                context["deployer"],
                context["target"],
                context["sync_dir"],
                context["device"],
                context["names"],
                context["session"],
                idle_provider=self.idle_provider,
                idle_threshold=context["idle_seconds"],
            )
        context.pop("deployer")
        if not context["argv"]:
            raise ValueError("Windows 需要小狼毫部署程序")
        return self.run_wrapper(**context)

    def service(self, action, args, script, target=None):
        from client.platforms.windows.windows_service import manage_windows

        return manage_windows(action, args, script, target)


_executors = {}


def close_executors():
    for executor in _executors.values():
        executor.close()
    _executors.clear()


def get_executor(system=None):
    if system is None:
        from client.config.paths import platform_key

        key = platform_key()
    else:
        key = {"Windows": "windows", "Darwin": "macos", "Linux": "linux"}.get(
            system, system
        )
    if key in ("windows", "linux", "macos"):
        if key not in _executors:
            _executors[key] = (
                WindowsExecutor() if key == "windows" else UnixExecutor(key)
            )
        return _executors[key]
    raise ValueError("不支持的执行平台")
