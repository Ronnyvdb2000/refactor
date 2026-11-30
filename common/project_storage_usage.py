"""Bounded, paginated R2 inventory and explicit project storage admission checks.

No deletion or remote configuration changes. The limit covers stored project
objects, including probe evidence; backtest objects are accounted separately.
It is a runner admission limit, not a provider billing cap.
"""
from datetime import datetime


MAX_OBJECTS = 200000


def inventory(objects, *, max_objects=MAX_OBJECTS):
    if type(max_objects) is not int or not 1 <= max_objects <= MAX_OBJECTS:
        raise ValueError('Invalid project inventory object limit')
    result, keys, tokens = [], set(), set()
    arguments = dict(Bucket=objects.bucket,Prefix='project/v1/',MaxKeys=1000)
    while True:
        page = objects.client.list_objects_v2(**arguments)
        for entry in page.get('Contents',[]):
            key,size,modified = entry['Key'],entry['Size'],entry['LastModified']
            if (not isinstance(key,str) or not key.startswith('project/v1/')
                    or key in keys or type(size) is not int or size < 0
                    or not isinstance(modified,datetime) or modified.utcoffset() is None):
                raise ValueError('Invalid or duplicate project inventory entry')
            keys.add(key)
            result.append(dict(Key=key,Size=size,LastModified=modified))
            if len(result) > max_objects:
                raise ValueError('Project inventory exceeds object limit; no partial report')
        truncated = page.get('IsTruncated')
        if type(truncated) is not bool:
            raise ValueError('Inventory must explicitly confirm pagination completeness')
        if not truncated:
            return result
        token = page.get('NextContinuationToken')
        if not isinstance(token,str) or not token or token in tokens:
            raise ValueError('Incomplete or cyclic project inventory pagination')
        tokens.add(token)
        arguments['ContinuationToken'] = token


def usage(entries, *, max_bytes):
    if type(max_bytes) is not int or not 1 <= max_bytes <= 1024**4:
        raise ValueError('Project byte limit must be 1..1 TiB')
    groups = {name:dict(objects=0,bytes=0) for name in
              ('dumps','manifests','transactions','values','probes','other')}
    for entry in entries:
        relative = entry['Key'].removeprefix('project/v1/')
        group = relative.split('/',1)[0]
        group = group if group in groups else 'other'
        groups[group]['objects'] += 1
        groups[group]['bytes'] += entry['Size']
    total = sum(group['bytes'] for group in groups.values())
    return dict(status='within_limit' if total < max_bytes else 'limit_reached',
                project_bytes=total,project_objects=len(entries),max_project_bytes=max_bytes,
                remaining_bytes=max(0,max_bytes-total),groups=groups)


def require_capacity(report):
    if report['status'] != 'within_limit':
        raise RuntimeError('Project R2 storage admission limit reached; inspect storage report')
