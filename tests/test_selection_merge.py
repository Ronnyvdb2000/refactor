from maintenance.selection_merge import fill_first


def test_first_values_and_fill_blanks_without_mutation():
    first={'id':1,'koers':100,'zero':0,'flag':False,'rsi':None,'parameters':{'x':1,'y':None}}
    second={'id':2,'koers':102,'zero':9,'flag':True,'rsi':60,'parameters':{'x':2,'y':3,'z':4}}
    merged=fill_first(first,second)
    assert merged=={'id':1,'koers':100,'zero':0,'flag':False,'rsi':60,'parameters':{'x':1,'y':3,'z':4}}
    assert first['parameters']['y'] is None


def test_later_rows_only_fill_remaining_blanks():
    assert fill_first(fill_first({'x':''},{'x':5}),{'x':6})=={'x':5}


def test_collapse_verifies_before_deletion():
    from maintenance.selection_merge import collapse
    from datetime import date
    import pytest
    class Cursor:
        rowcount=1
        def __init__(self,fail=False):self.fail=fail;self.commands=[];self.saved=None
        def execute(self,query,args=None):
            self.commands.append((str(query),args))
            if args and hasattr(args[0],'adapted'):self.saved=args[0].adapted
        def fetchall(self):return [(1,{'id':1,'ticker':'A','datum':'2026-12-28','koers':100,'rsi':None}),(2,{'id':2,'ticker':'A','datum':'2026-12-28','koers':102,'rsi':60})]
        def fetchone(self):return ({'broken':True} if self.fail else self.saved,)
    cur=Cursor()
    assert collapse(cur,date(2026,12,28))==1
    assert cur.saved['koers']==100 and cur.saved['rsi']==60
    assert cur.commands[-1][1]==([2],)
    cur=Cursor(True)
    with pytest.raises(ValueError):collapse(cur,date(2026,12,28))
    assert not any('DELETE' in q for q,_ in cur.commands)
