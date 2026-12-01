from types import SimpleNamespace
import pytest
from maintenance import project_r2_delivery_probe as probe


class Connection:
    def __init__(self,previous=None,insert=True,fail_commit=False):
        self.previous=previous;self.insert=insert;self.commits=0;self.sql=[];self.fail_commit=fail_commit
    def cursor(self):return self
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def execute(self,sql,args):self.sql.append((sql,args))
    def fetchone(self):
        return self.previous if self.sql[-1][0].startswith('SELECT status') else ((probe.EVENT,) if self.insert else None)
    def commit(self):
        if self.fail_commit:raise RuntimeError('durable claim failed')
        self.commits+=1


def test_claim_is_committed_before_one_external_delivery():
    conn=Connection();calls=[]
    def deliver(text,token,chat):
        assert conn.commits==1
        assert 'geen paperresultaat' in text
        calls.append(True)
        return 'sent',123
    assert probe.send_once(conn,'token','chat',sender=deliver)==(123,True)
    assert len(calls)==1 and conn.commits==2
    assert conn.sql[-1][1][:2]==('sent',123)


def test_confirmed_message_is_never_sent_twice():
    import hashlib
    conn=Connection(previous=('sent',hashlib.sha256(probe.TEXT.encode()).hexdigest(),123))
    assert probe.send_once(conn,'token','chat',sender=lambda *a:pytest.fail('duplicate'))==(123,False)
    assert conn.commits==0


@pytest.mark.parametrize('previous', [('claimed','hash',None),('uncertain','hash',None),('failed','hash',None),('sent','changed',123)])
def test_existing_uncertain_or_changed_claim_never_retries(previous):
    with pytest.raises(RuntimeError,match='no automatic resend'):
        probe.send_once(Connection(previous=previous),'token','chat',sender=lambda *a:pytest.fail('resend'))


def test_failed_durable_claim_prevents_network():
    with pytest.raises(RuntimeError,match='durable claim'):
        probe.send_once(Connection(fail_commit=True),'token','chat',sender=lambda *a:pytest.fail('uncommitted claim'))


def test_missing_credentials_or_batch_prevents_delivery():
    with pytest.raises(ValueError):probe.send_once(Connection(),'', 'chat')
    with pytest.raises(RuntimeError,match='Missing batch'):
        probe.send_once(Connection(insert=False),'token','chat',sender=lambda *a:pytest.fail('missing batch'))


def test_ambiguous_transport_is_acknowledged_and_never_automatically_retried():
    conn=Connection()
    with pytest.raises(RuntimeError,match='not confirmed'):
        probe.send_once(conn,'token','chat',sender=lambda *a:('uncertain',None))
    assert conn.commits==2 and conn.sql[-1][1][:2]==('uncertain',None)


def test_delivery_probe_rejects_production_namespace(monkeypatch,tmp_path):
    import json
    config=tmp_path/'config.json';config.write_text(json.dumps(dict(namespace='project/v1')))
    monkeypatch.setattr(probe,'CONFIG',config)
    monkeypatch.setattr(probe,'current_runtime',lambda:SimpleNamespace(journal=SimpleNamespace(key='project/v1/head.json')))
    with pytest.raises(ValueError,match='isolated namespace'):probe.require_runtime()
