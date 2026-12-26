import pytest
from zipfile import ZipFile
from core.tools import run
from core.windows import health, metrics


def test_operations(tmp_path):
    def act(op, text):
        return run(tmp_path, op, text)

    act("create", "src/test.py\nhello")
    act("copy", "src/test.py\nmirror.py")
    assert "mirror.py" in act("duplicates", "*")
    act("move", "mirror.py\nother/renamed.py")
    assert "other/renamed.py" in act("find", "renamed")
    with pytest.raises(FileExistsError):
        act("copy", "src/test.py\nother/renamed.py")
    act("archive", "sources.zip\nsrc/test.py\nother/renamed.py")
    act("extract", "sources.zip\nrecovered")
    assert act("read", "recovered/src/test.py") == "hello"


def test_archive_attack(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    with ZipFile(root / "unsafe.zip", "w") as z:
        z.writestr("first.txt", "ok")
        z.writestr("../other.txt", "unsafe")
    with pytest.raises(ValueError):
        run(tmp_path, "extract", "unsafe.zip\nimported")
    assert not (root / "other.txt").exists() and not (root / "imported").exists()


def test_metrics():
    data = health(metrics())
    assert data["memory"] > 0 and data["traffic"] >= 0 and data["power"]
    assert "RAM" in health([95, 96, 97, 98])["warnings"]
    assert "C:" in health([95, 96, 97, 98])["warnings"]
    assert "CPU" in health([95, 96, 97, 98])["warnings"]
