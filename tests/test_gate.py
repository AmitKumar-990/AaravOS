from unittest.mock import patch
import pytest
from scripts import score, probe
from core.routing import Unavailable
from core.engine import Engine
from core.store import Store


def test_gate(tmp_path, monkeypatch):
    assert not score.score()
    table = tmp_path / "tracker.tsv"
    monkeypatch.setattr(score, "TABLE", table)
    table.write_text("ID\tCriterion\tCurrent\tBaseline\n")
    with pytest.raises(ValueError):
        score.score()


def test_probe_no_consent():
    with patch("scripts.probe.credential") as secret, patch("scripts.probe.Router") as route:
        assert probe.probe("groq", False, route) == 2
        secret.assert_not_called()
        route.send.assert_not_called()


def test_exhausted_queue(tmp_path):
    store = Store(tmp_path)
    e = Engine(store)
    with (
        patch("core.engine.credential", return_value="mock"),
        patch("core.engine.cloud.request", side_effect=Unavailable),
    ):
        task = e.submit("home", "chat", "hello")
        e.tick()
        e.approve(task)
        with pytest.raises(Unavailable):
            e.future.result(3)
        e.tick()
        assert store.get(task)["state"] == "paused"
    e.pool.shutdown()
    store.db.close()
