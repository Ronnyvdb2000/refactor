import csv
import gzip
import hashlib
import json

import pytest

from maintenance.archive_backtest_duplicates import validate_request,verify_export


def request():
    return dict(mode='backup_only',max_payload_bytes=110000000,pairs=[dict(old_key='a_par_5d:old',keep_key='a_par_5d:keep')])


def test_scope_rejects_writes_overlap_and_excessive_archive():
    assert validate_request(request())==['a_par_5d:old']
    for value in [dict(request(),mode='delete'),dict(request(),max_payload_bytes=999999999),
                  dict(request(),pairs=[dict(old_key='a_par_5d:same',keep_key='a_par_5d:same')])]:
        with pytest.raises(ValueError):validate_request(value)


def test_csv_backup_handles_embedded_quotes_and_verifies_snapshot_bytes(tmp_path):
    path=tmp_path/'rows.csv.gz';snapshot=json.dumps(dict(raw_frame='a,"b"\nc'))
    with gzip.open(path,'wt',encoding='utf-8',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['run_key','selection_snapshot']);writer.writeheader()
        writer.writerow(dict(run_key='a_par_5d:old',selection_snapshot=snapshot))
    assert verify_export(path,['a_par_5d:old'],{'a_par_5d:old':hashlib.md5(snapshot.encode()).hexdigest()})=={'a_par_5d:old':1}
    with pytest.raises(ValueError,match='Snapshot'):verify_export(path,['a_par_5d:old'],{'a_par_5d:old':'wrong'})
    with pytest.raises(ValueError,match='Onverwachte'):verify_export(path,['other'])
