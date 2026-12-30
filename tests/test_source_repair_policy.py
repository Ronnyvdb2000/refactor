import unittest
from maintenance.source_repair_policy import manual_partial_repair


class ManualRepairPolicyTest(unittest.TestCase):
    def test_only_explicit_manual_true_enables_repair(self):
        for event in ('workflow_dispatch', 'schedule', 'workflow_run', 'push', None):
            for value in ('true', 'false', '', 'True', None):
                self.assertEqual(
                    manual_partial_repair(dict(GITHUB_EVENT_NAME=event,
                                               ALLOW_PARTIAL_SOURCE_REPAIR=value)),
                    event == 'workflow_dispatch' and value == 'true')

    def test_missing_authorization_is_disabled(self):
        self.assertFalse(manual_partial_repair({}))


if __name__ == '__main__':
    unittest.main()
