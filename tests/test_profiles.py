import pytest
from core.store import Store
from core.windows import private_root
from scripts.profile import copy_profile


def test_round_trip(tmp_path):
    source, snapshot, restored = [tmp_path / n for n in ("original", "backup", "restored")]
    for directory in (source, snapshot, restored):
        directory.mkdir()
    root = private_root(source)
    store = Store(root)
    k = store.enqueue("demo", "remind", "queued")
    store.message("demo", "user", "hello")
    store.db.close()
    (root / "workspace").mkdir()
    (root / "workspace/test.txt").write_text("fixture")
    (root / "export-secret.json").write_text("excluded")
    backup = copy_profile(source, snapshot)
    assert not (backup / "export-secret.json").exists()
    target = copy_profile(snapshot, restored, True)
    with pytest.raises(FileExistsError):
        copy_profile(snapshot, source, True)
    new = Store(target)
    assert new.get(k)["state"] == "interrupted"
    assert new.history("demo")[0]["body"] == "hello"
    assert (target / "workspace/test.txt").read_text() == "fixture"
    new.forget("demo")
    new.db.close()
    old = Store(root)
    assert old.history("demo") and old.get(k)["state"] == "queued"
    old.db.close()
