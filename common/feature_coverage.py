"""Explicit, bounded manual release of complete snapshots from a partial universe."""
NORMAL_MINIMUM = .80
MANUAL_MINIMUM = .50
MANUAL_MIN_VALID = 500
POLICY = dict(policy='manual_valid_snapshots_v1', minimum_coverage=MANUAL_MINIMUM,
              minimum_valid_tickers=MANUAL_MIN_VALID)


def publication_policy(cutoff, latest, counts, env):
    from maintenance.source_repair_policy import manual_partial_repair
    ratio = counts['valid_tickers'] / counts['expected_tickers']
    if (manual_partial_repair(env) and env.get('ALLOW_PARTIAL_TECHNICAL_REPAIR') == 'true'
            and str(latest) == str(cutoff)
            and MANUAL_MINIMUM <= ratio < NORMAL_MINIMUM
            and counts['valid_tickers'] >= MANUAL_MIN_VALID
            and counts['pending_tickers'] == 0):
        return MANUAL_MINIMUM, dict(POLICY)
    return NORMAL_MINIMUM, None


def release_floor(context):
    readiness = context['readiness']
    policy = readiness.get('technical_coverage')
    if policy is None:
        return NORMAL_MINIMUM
    counts = readiness['coverage_by_selection_date'][readiness['latest_selection_date']]
    if (policy != POLICY or context.get('source_event') != 'workflow_dispatch'
            or readiness['latest_selection_date'] != context['selection_cutoff']
            or counts['valid_tickers'] < MANUAL_MIN_VALID
            or readiness['minimum_coverage'] != MANUAL_MINIMUM):
        raise ValueError('Ongeldige expliciete gedeeltelijke technische vrijgave')
    return MANUAL_MINIMUM
