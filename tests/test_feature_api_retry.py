from unittest.mock import Mock, patch
import pytest
import requests
from maintenance.resolve_feature_manifest import request_with_retry
from maintenance import resolve_feature_manifest as resolver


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


@pytest.mark.parametrize('error', [requests.ConnectionError, requests.Timeout])
@patch('maintenance.resolve_feature_manifest.time.sleep')
def test_connection_setup_failure_retries(sleep, error):
    session = Mock()
    session.get.side_effect = [error('temporary'), response(200)]
    assert request_with_retry(session, 'https://api.github.com/test').status_code == 200
    assert session.get.call_count == 2
    sleep.assert_called_once_with(1)


@patch('maintenance.resolve_feature_manifest.time.sleep')
def test_interrupted_stream_restarts_without_reusing_partial_bytes(sleep):
    first, second = response(200), response(200)
    def interrupted(_):
        yield b'partial'
        raise requests.exceptions.ChunkedEncodingError('interrupted')
    first.iter_content = interrupted
    second.iter_content = lambda _: iter([b'complete'])
    first.close, second.close = Mock(), Mock()
    session = Mock()
    session.get.side_effect = [first, second]
    result = request_with_retry(session, 'https://api.github.com/test', stream=True,
                                consume=resolver.read_manifest_archive)
    assert result == b'complete'
    assert session.get.call_count == 2
    first.close.assert_called_once()
    second.close.assert_called_once()
    sleep.assert_called_once_with(1)


@patch('maintenance.resolve_feature_manifest.time.sleep')
def test_oversized_manifest_fails_immediately_and_closes_response(sleep, monkeypatch):
    monkeypatch.setattr(resolver, 'LIMIT', 5)
    result = response(200)
    result.iter_content = lambda _: iter([b'123', b'456'])
    result.close = Mock()
    session = Mock()
    session.get.return_value = result
    with pytest.raises(ValueError, match='Manifestarchief te groot'):
        request_with_retry(session, 'https://api.github.com/test', stream=True,
                           consume=resolver.read_manifest_archive)
    session.get.assert_called_once()
    result.close.assert_called_once()
    sleep.assert_not_called()
