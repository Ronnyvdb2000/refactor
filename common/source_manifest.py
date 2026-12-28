"""Frozen full-scan provenance; observation time and decision date are distinct."""
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import re


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def moment(value):
    value = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('Een expliciete tijdzone is vereist')
    return value.astimezone(timezone.utc)


def build_manifest(*, cycle_id, bot, universe, expected_keys, config_hash,
                   rows, available_at, origin_run_id, publication_run_id, publication_sha):
    available = moment(available_at)
    records = {}
    for key, payload, observed_at in rows:
        if key in records:
            raise ValueError('Dubbele bronwaarneming')
        observed = moment(observed_at)
        if observed > available:
            raise ValueError('Waarneming ligt na het beslismoment')
        records[key] = [key, payload, observed.isoformat()]
    if not records or set(records) != set(expected_keys):
        raise ValueError('Bronuniversum is niet volledig verwerkt')
    ordered = [records[key] for key in sorted(records)]
    dates = [record[2] for record in ordered]
    manifest = dict(schema_version=1, cycle_id=cycle_id, bot=bot,
        collection_complete=True, total=len(records), processed=len(records),
        usable=sum(row[1] is not None for row in ordered),
        first_observed_at=min(dates), last_observed_at=max(dates),
        available_at=available.isoformat(), decision_date=available.date().isoformat(),
        universe_hash=digest(universe), config_hash=config_hash,
        observations_hash=digest(ordered), origin_run_id=str(origin_run_id),
        publication_run_id=str(publication_run_id), publication_sha=publication_sha)
    return manifest, digest(manifest)


def validate_manifest(manifest, stored_hash, cutoff):
    try:
        if not isinstance(manifest, dict) or digest(manifest) != stored_hash:
            raise ValueError()
        if manifest['schema_version'] != 1 or manifest['collection_complete'] is not True:
            raise ValueError()
        total, processed, usable = (manifest[k] for k in ('total', 'processed', 'usable'))
        if any(type(x) is not int for x in (total, processed, usable)) or not 0 <= usable <= total or total <= 0 or processed != total:
            raise ValueError()
        first, last, available = (moment(manifest[k]) for k in ('first_observed_at', 'last_observed_at', 'available_at'))
        if not first <= last <= available or manifest['decision_date'] != available.date().isoformat():
            raise ValueError()
        cutoff = date.fromisoformat(cutoff) if isinstance(cutoff, str) else cutoff
        end = datetime.combine(cutoff + timedelta(days=1), time.min, timezone.utc)
        if available >= end:
            raise ValueError()
        if manifest['bot'] not in ('hoogl', 'beurssign') or not manifest['cycle_id']:
            raise ValueError()
        if any(not re.fullmatch('[0-9a-f]{64}', manifest[k]) for k in ('universe_hash', 'observations_hash', 'config_hash')):
            raise ValueError()
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError('Bronmanifest is onvolledig, gewijzigd of pas na de peildatum beschikbaar') from None
    return manifest


def project_source_runs(runs, cycles, cutoff):
    """Project only registered attempts; unrelated failed GitHub runs stay failed."""
    workflows = {'hoogl': 'run_01hoogl_full.yml', 'beurssign': 'run_01beurssignfull.yml'}
    projected = [dict(run) for run in runs]
    for cycle in cycles:
        registered = {str(cycle['origin_run_id']), *(str(x) for x in cycle['attempts'])}
        active = cycle['status'] in ('paused', 'running', 'publishing')
        verified = False
        if cycle['status'] == 'completed':
            try:
                validate_manifest(cycle['manifest'], cycle['manifest_hash'], cutoff)
                if cycle['manifest']['cycle_id'] != cycle['cycle_id'] or cycle['manifest']['bot'] != cycle['bot']:
                    raise ValueError('Verkeerde cyclus')
                verified = True
            except (ValueError, TypeError):
                pass
        if not any(str(run['id']) == str(cycle['origin_run_id']) for run in projected):
            # Long scans must remain visible even outside the GitHub lookback window.
            projected.append(dict(id=cycle['origin_run_id'], head_branch='main', event='workflow_dispatch',
                path='.github/workflows/' + workflows[cycle['bot']],
                created_at=moment(cycle['first_seen'] or cycle['updated_at']).isoformat()))
        for row in projected:
            if str(row['id']) not in registered:
                continue
            row['source_cycle_id'] = cycle['cycle_id']
            row['source_collection_only'] = (cycle['status'] == 'paused'
                and cycle.get('manifest') is None and cycle.get('manifest_hash') is None)
            row['source_origin_run_id'] = str(cycle['origin_run_id'])
            row['original_conclusion'] = row.get('conclusion')
            row.update(status='in_progress' if active else 'completed',
                       conclusion=None if active else ('success' if verified else 'failure'))
            if verified:
                row['source_manifest'] = dict(manifest=cycle['manifest'], manifest_hash=cycle['manifest_hash'])
    return projected
