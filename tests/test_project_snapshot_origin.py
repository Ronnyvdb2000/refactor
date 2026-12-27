from common.project_snapshot_origin import origin


def test_origin_records_creator_without_credentials_and_distinguishes_compaction():
    env = dict(GITHUB_WORKFLOW='Checkpoint', GITHUB_RUN_ID='42', GITHUB_RUN_ATTEMPT='2',
               GITHUB_JOB='checkpoint', GITHUB_EVENT_NAME='workflow_dispatch',
               GITHUB_SHA='a'*40, R2_SECRET_ACCESS_KEY='never-store-this')
    result = origin(env, source_backend='r2', include_internal=True, purpose='r2_compaction')
    assert result['operation'] == 'r2_compaction' and result['run_id'] == '42'
    assert result['run_attempt'] == '2' and result['workflow'] == 'Checkpoint'
    assert 'never-store-this' not in str(result)
    assert origin({}, source_backend='supabase', include_internal=False)['operation'] == 'snapshot_export'
    assert origin({}, source_backend='r2', include_internal=False)['workflow'] is None
