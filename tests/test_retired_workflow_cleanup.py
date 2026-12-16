import pytest
from maintenance import remove_retired_workflow as cleanup


def fixture():
    request=dict(workflow_id=cleanup.WORKFLOW,delete_failed_runs=True,expected_runs=77)
    rows=[dict(id=i,workflow_id=cleanup.WORKFLOW,status='completed',conclusion='failure') for i in range(77)]
    return request,rows


def test_exact_approved_failed_inventory_is_accepted(tmp_path):
    cleanup.validate(*fixture(),root=tmp_path)


@pytest.mark.parametrize('bad',['count','success','running','other_workflow','duplicate','missing_authorization','current_file'])
def test_rejects_changed_scope_successful_running_or_current_workflows(tmp_path,bad):
    request,rows=fixture()
    if bad=='count':rows.pop()
    elif bad=='success':rows[0]['conclusion']='success'
    elif bad=='running':rows[0]['status']='in_progress'
    elif bad=='other_workflow':rows[0]['workflow_id']=123
    elif bad=='duplicate':rows[0]['id']=rows[1]['id']
    elif bad=='missing_authorization':request['delete_failed_runs']=False
    else:
        path=tmp_path/cleanup.PATH;path.parent.mkdir(parents=True);path.write_text('current workflow')
    with pytest.raises(ValueError):cleanup.validate(request,rows,root=tmp_path)
