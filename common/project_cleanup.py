"""Reviewed cleanup plans under global coordination; never auto-enabled."""
import hashlib
import re

from botocore.exceptions import ClientError
from common.backtest_storage import canonical
from common.project_maintenance import coordinated
from common.project_retention import MANAGED


def digest(plan):
    if plan.get('status') != 'planned' or plan.get('dry_run') is not True:
        raise ValueError('A successful dry-run plan is required')
    # The total includes mutable lease/fence JSON; acquiring the cleanup lock
    # changes those bytes without changing a single deletion candidate.
    reviewed = {key:value for key,value in plan.items() if key != 'inspected_bytes'}
    return hashlib.sha256(canonical(reviewed)).hexdigest()


def apply(objects, build_plan, expected_digest, *, max_objects, max_bytes, namespace="project/v1", stop_requested=None):
    """Rebuild under the lock, compare the reviewed plan, then delete serially.

    Any uncertain DELETE or absent readback leaves the nonexpiring barrier in
    place. No automatic retry or barrier reset is implemented.
    """
    if not re.fullmatch(r'project/v1(?:/probes/[0-9]+)?',namespace):
        raise ValueError('Invalid cleanup namespace')
    allowed = MANAGED if namespace == 'project/v1' else re.compile(
        re.escape(namespace)+r'/(?:transactions|values)/[0-9a-f]{2}/[0-9a-f]{64}\.json\.gz')
    if (type(max_objects) is not int or not 1 <= max_objects <= 10000
            or type(max_bytes) is not int or not 1 <= max_bytes <= 8*1024**3):
        raise ValueError('Explicit bounded deletion limits are required')
    with coordinated(objects) as maintenance:
        plan = build_plan()
        if digest(plan) != expected_digest:raise ValueError('Reviewed cleanup plan changed')
        keys = plan['candidates']
        if (not isinstance(keys,list) or len(keys) != len(set(keys))
                or any(not isinstance(key,str) or not allowed.fullmatch(key) for key in keys)
                or len(keys)>max_objects or type(plan.get('candidate_bytes')) is not int
                or not 0 <= plan['candidate_bytes'] <= max_bytes):
            raise ValueError('Cleanup candidates exceed reviewed bounds')
        if not keys:return dict(status='cleanup_completed',objects_deleted=0)
        maintenance.begin_purge()
        deleted = 0
        for key in keys:
            # Stop only between confirmed deletions, then release the barrier
            # normally. An uncertain delete still propagates without retry.
            if stop_requested is not None and stop_requested():
                break
            maintenance.require(collector=True)
            # Never retry this call after an uncertain response. A stale request
            # could otherwise delete newly recreated content at the same key.
            objects.client.delete_object(Bucket=objects.bucket,Key=key)
            maintenance.require(collector=True)
            try:
                response = objects.client.get_object(Bucket=objects.bucket,Key=key)
            except ClientError as error:
                if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode') != 404:raise
            else:
                response['Body'].close()
                raise RuntimeError('Project object remains after deletion')
            deleted += 1
            if deleted % 100 == 0 or deleted == len(keys):
                print(f'Project cleanup deleted and verified absent: {deleted}/{len(keys)}', flush=True)
        maintenance.finish_purge()
        return dict(status='cleanup_completed',objects_deleted=deleted,plan_digest=expected_digest)
