import subprocess
from unittest.mock import Mock
import pytest
from maintenance.source_resume_version import resolve


def test_pin_requires_full_hash_cycle_and_ancestor():
    current, saved = 'a' * 40, 'b' * 40
    check = Mock()
    assert resolve('', current, '', check=check) == current
    check.assert_not_called()
    assert resolve(saved, current, 'hoogl:42', check=check) == saved
    assert check.call_args.args[0] == ['git', 'merge-base', '--is-ancestor', saved, current]
    for invalid in ('main', '--all', 'b' * 39):
        with pytest.raises(ValueError):
            resolve(invalid, current, 'hoogl:42', check=check)
    with pytest.raises(ValueError):
        resolve(saved, current, '', check=check)
    check.side_effect = subprocess.CalledProcessError(1, 'git')
    with pytest.raises(subprocess.CalledProcessError):
        resolve(saved, current, 'hoogl:42', check=check)
