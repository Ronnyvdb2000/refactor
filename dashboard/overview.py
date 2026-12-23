"""Generate a human-readable snapshot even when no new source data exists."""
import argparse
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import subprocess
import zipfile

from dashboard import artifact_sync


def cell(value):
    return html.escape(str(value)).replace('|', '/').replace('\n', ' ')


def render(root, manifest, now):
    lines = ['# Overzicht op aanvraag', '', 'Opgevraagd: '+now.isoformat(),
             '', 'Ophaalstatus: **'+cell(manifest['status'])+'**.',
             'Dit overzicht gebruikt beschikbare rapporten. Er zijn geen nieuwe scans of scores uitgevoerd.', '',
             '| Rapport | Bronartifact gemaakt (UTC) | Ouderdom | Bronrun |',
             '| --- | --- | --- | --- |']
    for name, origin in sorted(manifest['sources'].items()):
        try:
            created = datetime.fromisoformat(origin['created_at'].replace('Z', '+00:00'))
            if created.tzinfo is None or created > now:
                raise ValueError('Invalid source timestamp')
            hours = (now-created).total_seconds()/3600
            age = f'{hours:.1f} uur' + (' — ouder dan 24 uur' if hours > 24 else '')
            if name == 'pipeline_control.json' and hours > .5:
                age += ' — stuurstatus ouder dan 30 minuten; voortgang opnieuw controleren'
        except (ValueError, KeyError, TypeError):
            age = 'onbekend; brontijd niet betrouwbaar'
        lines.append('| '+cell(name)+' | '+cell(origin.get('created_at', 'onbekend'))+' | '
                     +cell(age)+' | '+cell(origin['run_id'])+' |')
    lines += ['', 'Artifactouderdom is geen bewijs van de peildatum van de marktdata.']
    if not manifest['sources']:
        lines += ['', '**Geen bevestigde rapporten beschikbaar in deze ophaalpoging.**',
                  'Eerdere lokale bestanden gelden hier niet als actueel.']
    if 'pipeline_control.json' in manifest['sources']:
        try:
            data = json.loads((root/'pipeline_control.json').read_text())
            status = data.get('source_status') or {}
            lines += ['', '## Laatste beschikbare pipeline-overzicht', '',
                      'Selectiedag: '+cell(data.get('selection_cutoff', 'onbekend'))+'.',
                      'Toelichting: '+cell(data.get('reason', 'niet gerapporteerd'))+'.',
                      f"Bronnen: {len(status.get('missing', []))} ontbrekend; "
                      f"{len(status.get('active', []))} actief; {len(status.get('failed_sources', []))} mislukt.",
                      'Verlopen tijdslots: '+str(len(data.get('expired_slots', [])))+'.',
                      'Dit is de toestand uit die bronrun, geen nieuwe live-controle van de hele keten.']
            feature = data.get('feature_recovery')
            if feature:
                sources = feature.get('sources') or {}
                lines += ['', '## Featurebouw voor de afgesloten selectiedag', '',
                          'Selectiedag: '+cell(feature['selection_cutoff'])+'.',
                          'Status: **'+cell(feature['state'])+'** — '+cell(feature['reason'])+'.',
                          f"Bronnen: {len(sources.get('missing', []))} ontbrekend; "
                          f"{len(sources.get('active', []))} actief; {len(sources.get('failed_sources', []))} mislukt.",
                          'Een voltooide workflow is nog geen gecontroleerde featurevrijgave of nieuwe modeluitvoering.']
            checkpoint = data.get('checkpoint_recovery')
            if checkpoint:
                label = 'BeursSignalen' if checkpoint.get('workflow') == 'run_01beurssign.yml' else 'Hoogland'
                lines += ['', label+'-checkpoint: **'+cell(checkpoint['status'])+'**; bronrun '
                          +cell(checkpoint['run_id'])+'.']
        except (OSError, ValueError, KeyError, AttributeError, TypeError) as error:
            lines += ['', 'Pipelinerapport niet leesbaar: '+type(error).__name__+'.']
    if 'project_r2_source_preflight.json' in manifest['sources']:
        try:
            data = json.loads((root/'project_r2_source_preflight.json').read_text())
            sources = data.get('sources') or {}
            lines += ['', '## Laatste broncontrole vóór featurebouw', '',
                      'Selectiedag: '+cell(data['selection_cutoff'])+'. Status: **'+cell(data['status'])+'**.',
                      cell(data.get('reason', 'Adviserende controle; duurzame broncontrole blijft vereist.'))]
            if data['status'] == 'blocked' and not sources:
                lines += ['Brongegevens ontbreken in dit rapport; raadpleeg de oorspronkelijke runlog.']
            lines += ['- Ontbrekende start: '+cell(value) for value in sources.get('missing', [])]
            lines += ['- Mislukte bron: '+cell(item['workflow'])+'; run '+cell(item['id'])
                      +' ('+cell(item.get('conclusion', 'onbekend'))+').' for item in sources.get('failed_sources', [])]
        except (OSError, ValueError, KeyError, AttributeError, TypeError) as error:
            lines += ['', 'Broncontrolerapport niet leesbaar: '+type(error).__name__+'.']
    if manifest['errors']:
        lines += ['', '## Ophaalproblemen', '']
        lines += ['- '+cell(error.get('artifact', 'verzameling'))+': '+cell(error['error'])
                  for error in manifest['errors']]
    return '\n'.join(lines)+'\n'


def generate(root, *, now=None):
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    try:
        manifest = artifact_sync.sync(root)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        manifest = dict(status='fetch_failed', sources={},
                        errors=[dict(artifact='verzameling', error=type(error).__name__)],
                        collected_at=now.isoformat())
        artifact_sync.write_json(root/'dashboard_sync.json', manifest)
    text = render(root, manifest, now)
    root.mkdir(parents=True, exist_ok=True)
    (root/'overview.md').write_text(text, encoding='utf-8')
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='dashboard-export')
    parser.add_argument('--summary')
    args = parser.parse_args()
    text = generate(args.output)
    if args.summary:
        with open(args.summary, 'a', encoding='utf-8') as stream:
            stream.write(text)
    print(text)


if __name__ == '__main__':
    main()
