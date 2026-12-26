import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from zipfile import ZipFile

from core.telegram import Owner
from core.tools import run
from core.windows import private_root


class Boundaries(unittest.TestCase):
    def test_documents(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            root = private_root(Path(folder))
            self.assertEqual(root, private_root(Path(folder)))
            run(root, "create", "t.csv\na,b\n1,2")
            self.assertIn("1 | 2", run(root, "preview", "t.csv"))
            path = root / "workspace" / "report.docx"
            with ZipFile(path, "w") as z:
                z.writestr("word/document.xml", "<p><t>sample</t></p>")
            self.assertIn("sample", run(root, "preview", "report.docx"))
            with ZipFile(path, "a") as z:
                z.writestr("../evil", "bad")
            with self.assertRaises(ValueError):
                run(root, "preview", "report.docx")
            self.assertFalse((root / "evil").exists())

    def test_telegram(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        owner = Owner(42, 42)
        msg = {
            "from": {"id": 42, "is_bot": False},
            "chat": {"type": "private", "id": 42},
            "text": "hello",
            "date": int(time.time()),
        }
        for bad in [
            {"from": {"id": 1, "is_bot": False}},
            {"chat": {"id": 42, "type": "group"}},
            {"chat": {"id": 1, "type": "private"}},
            {"date": 0},
            {"forward_origin": {}},
        ]:
            with self.assertRaises(PermissionError):
                owner.accept(db, dict(update_id=1, message=msg | bad))
        update = dict(update_id=1, message=msg)
        self.assertEqual(owner.accept(db, update), "hello")
        with self.assertRaises(PermissionError):
            owner.accept(db, update)
