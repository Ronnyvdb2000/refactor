from unittest.mock import Mock, patch
import pytest
import requests
from maintenance.resolve_feature_manifest import request_with_retry


def response(status):
    result = requests.Response()
    result.status_code = status
    result.url = "https://api.github.com/test"
    result._content = b"{}"
    result._content_consumed = True
    return result


@patch("maintenance.resolve_feature_manifest.time.sleep")
def test_retry_502(sleep):
    session = Mock()
    session.get.side_effect = [response(502), response(200)]
    assert request_with_retry(session, "https://api.github.com/test").status_code == 200
    assert session.get.call_count == 2
    sleep.assert_called_once_with(1)


@patch("maintenance.resolve_feature_manifest.time.sleep")
def test_permanent_failure(sleep):
    session = Mock()
    session.get.return_value = response(404)
    with pytest.raises(requests.HTTPError):
        request_with_retry(session, "https://api.github.com/test")
    assert session.get.call_count == 1
    sleep.assert_not_called()


@patch("maintenance.resolve_feature_manifest.time.sleep")
def test_retry_limit(sleep):
    session = Mock()
    session.get.side_effect = [response(503) for _ in range(5)]
    with pytest.raises(requests.HTTPError):
        request_with_retry(session, "https://api.github.com/test", stream=True)
    assert session.get.call_count == 5
    assert [c.args[0] for c in sleep.call_args_list] == [1, 2, 4, 8]
