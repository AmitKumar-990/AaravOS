import json
from threading import Event
from unittest.mock import patch
import pytest
import httpx
from core.store import Store
from core.engine import Engine
from core.routing import Router, ProviderFailure, parse_response


def test_source_actions():
    from core.browser import report_links

    stem = "research-" + "a" * 32
    prefix = f"Saved {stem}.txt and {stem}.json\n[1] "
    url = "https://docs.python.org/3/tutorial/"
    assert report_links(prefix + url + " — Tutorial") == [url]
    assert report_links(prefix + "https://example.org — Reject") == []
    assert report_links(url) == []


def test_identity_separation():
    from core.identity import human_name, check_identity
    from core.routing import classify

    records = [
        {"role": "preference", "source": 1, "body": "Preferred name - Amit."},
        {"role": "assistant", "source": 2, "body": "Call me Bob"},
    ]
    name = human_name("Recent messages: " + json.dumps(records) + "\nRequest: Hello")
    assert name == "Amit"
    check_identity("I'm Aarav. How can I help, Amit?", name)
    with pytest.raises(ValueError) as exc:
        check_identity("Hello! Amit here — how can I help you today?", name)
    assert "names conflicted" in classify(exc.value)


@pytest.mark.parametrize(
    "code,reason",
    [
        (400, "Invalid request"),
        (401, "credential"),
        (403, "Access denied"),
        (404, "Model unavailable"),
        (408, "timed out"),
        (429, "cooldown"),
        (503, "service error"),
    ],
)
def test_failures(code, reason):
    router = Router(httpx.MockTransport(lambda req: httpx.Response(code)))
    with pytest.raises(ProviderFailure, match=reason):
        router.send({"openrouter": "fake"}, "", "", Event())


def test_lifecycle(tmp_path):
    store = Store(tmp_path)
    e = Engine(store)
    e.router = Router(
        httpx.MockTransport(lambda req: httpx.Response(429, headers={"Retry-After": "30"}))
    )
    try:
        with patch("core.engine.credential", return_value="test"):
            k = e.submit("Home", "chat", "hello", client="once", local=True)
            e.tick()
            e.approve(k)
            with pytest.raises(ProviderFailure):
                e.future.result(3)
            e.tick()
            assert store.get(k)["state"] == "provider_wait"
            with pytest.raises(ValueError):
                e.retry(k, "Home")
            assert e.submit("Home", "chat", "hello", client="once") == k
            assert len(store.timeline("Home")) == 1
            e.pool.shutdown()
            store.db.close()
            store = Store(tmp_path)
            e = Engine(store)
            assert e.submit("Home", "chat", "hello", client="once") == k
            assert len(store.timeline("Home")) == 1 and e.router.cooldown
            e.router.cooldown.clear()
            e.retry(k, "Home")
            e.tick()
            assert e.preview[0] == k
            e.cancel_one(k, "Home")
            assert store.timeline("Home")[0]["state"] == "cancelled"
            assert e.submit("Home", "chat", "hello", client="twice", local=True) != k
    finally:
        e.pool.shutdown()
        store.db.close()


def test_schema_failure():
    for body, reason in [
        ("not json", "Malformed"),
        ('{"reply":"ok","steps":[{"action":"shell","payload":"cmd"}]}', "Unsupported tool"),
    ]:
        msg = {"choices": [{"delta": {"content": body}}]}
        r = Router(
            httpx.MockTransport(
                lambda req: httpx.Response(200, text="data: " + json.dumps(msg) + "\n")
            )
        )
        with pytest.raises(ProviderFailure, match=reason):
            r.send({"openrouter": "fake"}, "", "", Event())
        assert not r.cooldown
    assert parse_response('```json\n{"reply":"ok","steps":[]}\n```') == ("ok", [])


def test_volume_schema():
    assert (
        parse_response('{"reply":"","steps":[{"action":"volume","payload":"50%"}]}')[1][0][
            "payload"
        ]
        == "50%"
    )
    with pytest.raises(ValueError):
        parse_response('{"reply":"","steps":[{"action":"volume","payload":"150%"}]}')
