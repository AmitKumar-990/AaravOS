import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.engine import Engine
from core.store import Store


class QueueTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(d.cleanup)
        self.s = Store(Path(d.name))
        self.addCleanup(self.s.db.close)
        self.e = Engine(self.s)
        self.addCleanup(self.e.pool.shutdown)

    def test_queue(self):
        k = self.e.submit("Home", "create", "note.txt\nhello")
        self.e.tick()
        self.assertFalse((self.s.root / "workspace").exists())
        self.e.toggle(k)
        self.assertEqual(self.s.get(k)["state"], "paused")
        self.e.toggle(k)
        self.e.tick()
        with self.assertRaises(ValueError):
            self.e.approve("wrong")
        self.e.approve(k)
        with self.assertRaises(ValueError):
            self.e.approve(k)
        self.e.future.result(3)
        self.e.tick()
        self.assertEqual(self.s.get(k)["state"], "completed")
        self.assertEqual((self.s.root / "workspace/note.txt").read_text(), "hello")

    def test_stop(self):
        keys = [self.e.submit("Home", "remind", "later", 60) for _ in range(5)]
        self.e.cancel(True)
        self.assertTrue(all(self.s.get(k)["state"] == "cancelled" for k in keys))

    @patch("core.engine.credential", return_value="test")
    @patch("core.engine.cloud.request")
    def test_untrusted_plan(self, request, key):
        request.return_value = ("proposed", [dict(action="create", payload="item.txt\nhello")])
        k = self.e.submit("Home", "chat", "test")
        self.e.tick()
        request.assert_not_called()
        self.e.approve(k)
        self.e.future.result(3)
        self.e.tick()
        self.assertFalse((self.s.root / "workspace").exists())
        self.assertEqual(
            self.s.db.execute("select count(*) from tasks where state='paused'").fetchone()[0], 1
        )
