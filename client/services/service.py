"""Dispatch user service actions through the selected platform."""
def manage(action, args, script, target=None):
    from client.platforms.platform_execution import get_executor

    return get_executor().service(action, args, script, target)
