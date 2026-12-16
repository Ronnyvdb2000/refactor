"""Snelle controle op een vertrouwde, geslaagde featurebouw, zonder database.

Gebruikt dezelfde regels als maintenance.resolve_feature_manifest (resolve), maar
schrijft niets: geen manifestbestand, geen GITHUB_ENV, geen databaseverbinding.

Doel: een R2-workflow laat de GitHub-controle eerst lopen, vóór het trage herstel van
de R2-database (circa 2 minuten). Faalt de featurebouw, dan stopt de job binnen
seconden. De echte, bindende controle blijft maintenance.resolve_feature_manifest
binnen de R2-run; dit is uitsluitend een vroege waarschuwing.
"""
import json
import os

from common.feature_pipeline import validate_feature_context

import requests

from maintenance.resolve_feature_manifest import resolve


def main():
    with requests.Session() as session:
        session.headers.update(Authorization=f"Bearer {os.environ['GITHUB_TOKEN']}",
                               Accept='application/vnd.github+json')
        payload, expected = resolve(session, os.environ['GITHUB_REPOSITORY'],
                                     os.getenv('FEATURE_EXPECTED_RUN_ID'))
    validate_feature_context(json.loads(payload))
    print('Featurebouw bevestigd (preflight): run ' + expected['source_run_id']
          + ' poging ' + expected['source_run_attempt']
          + ' sha ' + expected['source_sha'][:7], flush=True)


if __name__ == '__main__':
    main()
