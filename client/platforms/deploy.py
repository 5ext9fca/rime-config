"""Deploy changed resources with durable retries and explicit completion evidence."""

import json
import os
import subprocess

from client.storage.config_paths import safe_path


def execute_platform(platform, target, policy, session, idle_provider=None):
    argv = policy["commands"].get(platform)
    if argv:
        receipt = session / "receipt.json"
        subprocess.run(
            argv,
            check=True,
            timeout=240,
            env=dict(
                os.environ,
                RIME_USER_DIR=str(target),
                RIME_DEPLOY_RECEIPT=str(receipt),
                RIME_DEPLOY_IDLE_SECONDS=str(policy["idle_seconds"]),
            ),
        )
        evidence = json.loads(safe_path(session, "receipt.json").read_text())
        if evidence.get("status") not in ("success", "deferred"):
            raise ValueError("Missing deployment completion receipt")
        return evidence
    if platform == "windows":
        from client.platforms.windows.weasel_deploy import run

        return run(target, policy, session, idle_provider=idle_provider)
    if platform == "macos":
        from client.platforms.macos.squirrel_maintenance import run

        return run(
            target,
            policy["idle_seconds"],
            session,
            "deploy",
            idle_provider=idle_provider,
        )
    if platform != "linux":
        raise ValueError("Unsupported deployment platform")
    from client.platforms.linux.fcitx_maintenance import run

    return run(
        target, policy["idle_seconds"], session, "deploy", idle_provider=idle_provider
    )
