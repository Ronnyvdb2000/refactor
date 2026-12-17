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


def test_v3_follow_retains_stored_protocol_and_never_opens_more_baskets(monkeypatch):
    from analyses import paper_versions
    conn,subject=environment(monkeypatch,dict(top_n=10,implementation_hash='a'*64))
    subject.TRIAL='paper_10d_usd_v3'
    subject.run.side_effect=lambda *a,**kw:dict(new_batch=subject.freeze_batch(conn,None,None))
    def load(version):
        assert version==3
        return subject
    monkeypatch.setattr(paper_versions,'engine',load)
    follow.follow_v3()
    assert subject.PROTOCOL['implementation_hash']=='a'*64
    subject.run.assert_called_once()
    assert subject.freeze_batch(conn,None,None) is None


def test_absent_optional_v3_is_not_created_or_calculated(monkeypatch):
    conn,subject=environment(monkeypatch,{})
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value=None
    assert follow.follow_engine(subject,required=False) is None
    subject.run.assert_not_called()
    assert all(c.args[0].startswith('SELECT') for c in conn.cursor.return_value.__enter__.return_value.execute.call_args_list)
