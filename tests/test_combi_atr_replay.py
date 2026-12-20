"""Regression for TOT.TO's two production preparations on 2026-12-16."""
from copy import deepcopy
import unittest

from maintenance.project_r2_combi import same_selection, conflict_report


class AtrReplayTests(unittest.TestCase):
    def setUp(self):
        self.old = {'atr_pct': 4.693478451388964,
                    'research_signal': {'atr_pct': 4.693478451388964, 'score': 1.55},
                    'strategieen': 'bot_00Fisher, bot_01kasstr'}
        self.new = deepcopy(self.old)
        self.new['atr_pct'] = 4.693478451388975
        self.new['research_signal']['atr_pct'] = self.new['atr_pct']

    def test_observed_roundoff_is_equivalent_without_mutating_stored_values(self):
        before = deepcopy(self.old)
        self.assertTrue(same_selection(34.31, 34.31, self.old, self.new))
        self.assertEqual(self.old, before)
        row = dict(ticker='TOT.TO', datum='2026-12-15', strategie='bot_combi_volatiel')
        self.assertEqual(conflict_report(row, [(True, 34.31, 34.31, self.old, self.new)])['conflicts'], [])

    def test_real_changes_still_conflict(self):
        for field, value in [('atr_pct', 4.694), ('strategieen', 'different'), ('extra', None)]:
            changed = deepcopy(self.new)
            changed[field] = value
            self.assertFalse(same_selection(34.31, 34.31, self.old, changed))
        self.assertFalse(same_selection(34.31, 34.31000001, self.old, self.new))
        self.new['research_signal']['score'] = 1.55000000000001
        self.assertFalse(same_selection(34.31, 34.31, self.old, self.new))

    def test_missing_and_invalid_atr_cannot_be_treated_as_roundoff(self):
        for value in [None, True, '4.693478451388975', float('nan'), float('inf')]:
            changed = deepcopy(self.new)
            changed['atr_pct'] = value
            self.assertFalse(same_selection(34.31, 34.31, self.old, changed))


if __name__ == '__main__':
    unittest.main()


def test_complete_production_replay_keeps_all_existing_rows_immutable():
    import json
    from pathlib import Path
    fixture=json.loads((Path(__file__).parent/'fixtures/combi_replay_20261220.json').read_text())
    assert len(fixture['pairs'])==13
    for pair in fixture['pairs']:
        a,b=pair['stored'],pair['prepared']
        before=deepcopy(a)
        assert same_selection(a['koers'],b['koers'],a['parameters'],b['parameters']),a['ticker']
        assert conflict_report(b,[(True,a['koers'],b['koers'],a['parameters'],b['parameters'])])['conflicts']==[]
        assert a==before


def test_atr_tolerance_is_absolute_bounded_and_does_not_cover_scores():
    from maintenance.project_r2_combi import ATR_REPLAY_ABS_TOL
    assert ATR_REPLAY_ABS_TOL==1e-8
    old={'atr_pct':5.,'research_signal':{'atr_pct':5.,'score':1.}}
    for delta,expected in [(5e-9,True),(2e-8,False)]:
        new=deepcopy(old);new['atr_pct']+=delta;new['research_signal']['atr_pct']+=delta
        assert same_selection(2.566,2.566,old,new) is expected
    new=deepcopy(old);new['research_signal']['score']+=1e-12
    assert not same_selection(2.566,2.566,old,new)
    assert not same_selection(2.566,2.566000000001,old,old)
    # No relative tolerance that grows with the size of ATR.
    old={'atr_pct':1e8};new={'atr_pct':1e8+1e-6}
    assert not same_selection(1,1,old,new)
