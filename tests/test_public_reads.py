import io
from decimal import Decimal
from urllib.error import HTTPError

import pytest

from tools import deal_history


def test_public_read_retries_a_transient_service_error(monkeypatch):
    attempts = []
    sleeps = []

    def open_read(request, *, timeout):
        attempts.append((request.full_url, request.get_method(), timeout))
        if len(attempts) == 1:
            raise HTTPError(request.full_url, 503, "Unavailable", {}, None)
        return io.BytesIO(b'{"value":0.1}')

    monkeypatch.setattr(deal_history, "urlopen", open_read)
    monkeypatch.setattr(deal_history.time, "sleep", sleeps.append)
    assert deal_history.get_json("https://example.test/data", {"id": 1}) == {
        "value": Decimal("0.1")
    }
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert attempts[0][1] == "GET" and sleeps == [1]


@pytest.mark.parametrize("status,expected", [(400, 1), (503, 3)])
def test_public_read_preserves_failure_after_bounded_retries(
    monkeypatch, status, expected
):
    attempts = []

    def open_read(request, *, timeout):
        attempts.append(1)
        raise HTTPError(request.full_url, status, "Unavailable", {}, None)

    monkeypatch.setattr(deal_history, "urlopen", open_read)
    monkeypatch.setattr(deal_history.time, "sleep", lambda _: None)
    with pytest.raises(HTTPError) as error:
        deal_history.get_json("https://example.test/data", {})
    assert error.value.code == status and len(attempts) == expected


def test_get_json_omits_trailing_question_mark_and_retries_http_exception(monkeypatch):
    from http.client import RemoteDisconnected

    calls = []

    def open_read(request, *, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise RemoteDisconnected("closed")
        return io.BytesIO(b'{"ok":true}')

    monkeypatch.setattr(deal_history, "urlopen", open_read)
    monkeypatch.setattr(deal_history.time, "sleep", lambda _: None)
    assert deal_history.get_json("https://example.test/data", {}) == {"ok": True}
    assert calls == ["https://example.test/data", "https://example.test/data"]


def test_corrupt_price_cache_refetches_cleanly(tmp_path, monkeypatch):
    import hashlib

    digest = hashlib.sha256(b"tok|100|200|1").hexdigest()
    cache_file = tmp_path / f"{digest}.json.gz"
    cache_file.write_bytes(b"not-gzip")
    monkeypatch.setattr(
        deal_history,
        "get_json",
        lambda *a, **kw: {"history": [{"t": 150, "p": "0.5"}]},
    )
    assert deal_history.token_prices("tok", 100, 200, tmp_path) == [(150, 0.5)]


def test_retired_price_history_returns_partial_tape(tmp_path, monkeypatch):
    from urllib.error import HTTPError

    calls = []

    def read(endpoint, params, **_):
        calls.append(params["startTs"])
        if len(calls) == 1:
            return {"history": [{"t": 150, "p": "0.5"}]}
        raise HTTPError(endpoint, 410, "Gone", {}, None)

    monkeypatch.setattr(deal_history, "get_json", read)
    assert deal_history.token_prices("retired", 100, 200000, tmp_path) == [(150, 0.5)]
    assert len(calls) == 2
