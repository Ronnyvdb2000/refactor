from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from analyses import paper_legacy_follow as follow


def environment(monkeypatch,stored):
    conn=MagicMock();conn.__enter__.return_value=conn
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value=(stored,)
    engine=SimpleNamespace(TRIAL='frozen-v1',PROTOCOL=dict(top_n=10,implementation_hash='b'*64),
                           freeze_batch=lambda: 'would-open',provider=lambda *a:(None,None),
                           refresh_prices=MagicMock(), run=MagicMock(return_value={'status':'followed'}))
    monkeypatch.setattr(follow,'legacy',engine)
    monkeypatch.setattr(follow,'project_connect',lambda *a,**k:conn)
    monkeypatch.setenv('SUPABASE_DB_URL','logical-project')
    return conn,engine


def test_legacy_follows_frozen_training_hash_without_new_decisions(monkeypatch):
    stored=dict(top_n=10,implementation_hash='a'*64)
    conn,engine=environment(monkeypatch,stored)
    follow.main()
    assert engine.PROTOCOL==stored and engine.freeze_batch() is None
    assert engine.run.call_args.args==(conn,)
    assert callable(engine.run.call_args.kwargs['fetch'])


def test_legacy_rejects_changed_economic_protocol(monkeypatch):
    conn,engine=environment(monkeypatch,dict(top_n=9,implementation_hash='a'*64))
    with pytest.raises(ValueError,match='uitvoering gewijzigd'):follow.main()
    engine.run.assert_not_called()
