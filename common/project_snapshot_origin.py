"""Non-secret execution provenance for newly verified checkpoint manifests."""


def origin(environment, *, source_backend, include_internal, purpose='snapshot_export'):
    return dict(version=1, workflow=environment.get('GITHUB_WORKFLOW'),
                workflow_ref=environment.get('GITHUB_WORKFLOW_REF'),
                run_id=environment.get('GITHUB_RUN_ID'),
                run_attempt=environment.get('GITHUB_RUN_ATTEMPT'),
                job=environment.get('GITHUB_JOB'),
                event=environment.get('GITHUB_EVENT_NAME'),
                source_sha=environment.get('GITHUB_SHA'),
                operation=purpose,
                include_internal=bool(include_internal), source_backend=source_backend)
