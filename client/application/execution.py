from client.core.plans import validate, STAGES_V7


def execute_workflow(plan, handlers=None, publish=None, *, prepare=None):
    """Dispatch only known stages; callers own observations and side effects.

    Remote/refresh handlers may return failed outcomes for existing retry
    semantics. Unexpected exceptions still abort, preserving current behavior.
    """
    validate(plan, "workflow-plan")
    report = {
        "kind": "workflow-result",
        "version": plan["version"],
        "platform": plan["platform"],
        "steps": [
            {"id": i["id"], "status": "pending", "reason": "not-started"}
            for i in plan["steps"]
        ],
    }
    if publish:
        publish(report)
    handlers = prepare_handlers(handlers, prepare, publish, report)
    results, outcomes = [], {}
    for item in plan["steps"]:
        if item["action"] == "skip":
            outcome = {"status": "skipped", "reason": item["reason"]}
        elif any(
            outcomes[d]["status"] in ("failed", "blocked") for d in item["requires"]
        ):
            outcome = {"status": "blocked", "reason": "dependency-failed"}
        else:
            try:
                outcome = handlers[item["id"]]()
                if (
                    not isinstance(outcome, dict)
                    or set(outcome) != {"status", "reason"}
                    or outcome["status"]
                    not in ("success", "skipped", "deferred", "blocked", "failed")
                    or not isinstance(outcome["reason"], str)
                ):
                    raise ValueError("执行器返回了无效结果")
            except BaseException:
                report["steps"] = results + [
                    {"id": item["id"], "status": "failed", "reason": "executor-error"}
                ]
                report["steps"] += [
                    {"id": s["id"], "status": "blocked", "reason": "run-aborted"}
                    for s in plan["steps"][len(results) + 1 :]
                ]
                if publish:
                    publish(report)
                raise
        outcomes[item["id"]] = outcome
        results.append({"id": item["id"], **outcome})
    report["steps"] = results
    if publish:
        publish(report)
    return report


def prepare_handlers(handlers, prepare, publish, report):
    if prepare:
        try:
            handlers = prepare()
        except BaseException:
            for step in report["steps"]:
                step.update(status="blocked", reason="preparation-failed")
            if publish:
                publish(report)
            raise
    if (
        not handlers
        or set(handlers) != set(STAGES_V7)
        or not all(callable(v) for v in handlers.values())
    ):
        raise ValueError("工作流执行器不完整")
    return handlers
