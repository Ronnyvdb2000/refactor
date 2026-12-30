"""Explicit manual repair policy; source gaps remain in the release manifest."""


def manual_partial_repair(env):
    return (env.get('GITHUB_EVENT_NAME') == 'workflow_dispatch'
            and env.get('ALLOW_PARTIAL_SOURCE_REPAIR') == 'true')
