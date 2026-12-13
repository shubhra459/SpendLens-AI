from unittest.mock import Mock
from src import batch


class ServerError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__('private request details')


def test_transient_error_recovers(monkeypatch):
    pause = Mock()
    monkeypatch.setattr(batch, 'sleep', pause)
    extract = Mock(side_effect=[ServerError(503), 'receipt'])
    assert batch._extract_with_retry(extract, b'pdf', 'application/pdf') == 'receipt'
    assert extract.call_count == 2
    pause.assert_called_once_with(2)


def test_permanent_error_not_retried(monkeypatch):
    import pytest
    pause = Mock()
    monkeypatch.setattr(batch, 'sleep', pause)
    extract = Mock(side_effect=ServerError(400))
    with pytest.raises(ServerError):
        batch._extract_with_retry(extract, b'pdf', 'application/pdf')
    assert extract.call_count == 1
    pause.assert_not_called()


def test_persistent_error_bounded_and_safe(monkeypatch):
    import pytest
    monkeypatch.setattr(batch, 'sleep', Mock())
    extract = Mock(side_effect=ServerError(500))
    with pytest.raises(ServerError) as result:
        batch._extract_with_retry(extract, b'pdf', 'application/pdf')
    assert extract.call_count == 2
    message = batch._processing_error(result.value)
    assert 'HTTP 500' in message and 'private' not in message
