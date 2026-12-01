from uuid import uuid4
import pytest
from common.backtest_storage import R2Store
from common.project_journal import Journal
from maintenance.project_r2_progress import progress
from test_project_journal import MemoryS3


def test_progress_follows_bounded_chain_and_never_writes():
    objects=R2Store(MemoryS3(),'private-test','project/v1/probes/123/transactions')
    journal=Journal(objects,'project/v1/probes/123')
    state=journal.initialize('a'*64)
    for _ in range(3):state=journal.append(*state,str(uuid4()),dict(changes=[dict(table='paper_prices',old=None,new='{}')],sequences=[]))
    before=dict(objects.client.values)
    result=progress(objects,'project/v1/probes/123',limit=2)
    assert result['sequence']==3 and result['recent_transactions']==2
    assert result['recent_table_changes']==dict(paper_prices=2)
    assert objects.client.values==before and result['objects_modified']==0
    with pytest.raises(ValueError):progress(objects,'project/v1')
