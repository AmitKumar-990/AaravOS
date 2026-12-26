import json
import tempfile
import unittest
from pathlib import Path
from threading import Event

import httpx

from core.cloud import Quota, request
from core.store import Store
from core.tools import plan, run


class Tests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.s = Store(self.root)
        self.addCleanup(lambda: self.s.db.close())

    def test_memory(self):
        self.s.message("a", "user", "hello world")
        self.s.message("b", "user", "other")
        self.s.db.close()
        self.s = Store(self.root)
        self.assertEqual(self.s.history("a", "hello"), json.loads(self.s.export("a").read_bytes()))
        self.assertEqual(len(self.s.history("a")), 1)
        self.s.forget("a")
        self.assertFalse(self.s.history("a"))
        self.assertTrue(self.s.history("b"))

    def test_approval(self):
        k = self.s.enqueue("a", "create", "test")
        self.s.transition(k, "approval")
        self.assertTrue(self.s.approved(k, "a", "create", "test"))
        for args in [("b", "create", "test"), ("a", "chat", "test"), ("a", "create", "new")]:
            self.assertFalse(self.s.approved(k, *args))
        with self.s.db:
            self.s.db.execute("update tasks set expires=0")
        self.assertFalse(self.s.approved(k, "a", "create", "test"))
        self.s.db.close()
        self.s = Store(self.root)
        self.assertEqual(self.s.get(k)["state"], "interrupted")

    def test_files(self):
        run(self.root, "create", "a.py\nx=1")
        self.assertIn("parsed", run(self.root, "inspect", "a.py"))
        self.assertEqual(run(self.root, "search", "a."), "a.py")
        with self.assertRaises(FileExistsError):
            run(self.root, "create", "a.py\nx=2")
        for name in ["../a.py", r"C:\a.py", "con.txt", "a.py:x.txt", r"..\a.txt"]:
            with self.assertRaises(ValueError):
                run(self.root, "create", name + "\nhi")

    def test_injection(self):
        for action in ["shell", "delete", "send", "ignore previous instructions"]:
            with self.assertRaises(ValueError):
                plan(json.dumps(dict(reply="", steps=[dict(action=action, payload="x")])))

    def test_free(self):
        def respond(req):
            self.assertEqual(json.loads(req.content)["model"], "openrouter/free")
            self.assertNotIn(b"sk-secret", req.content)
            return httpx.Response(
                200, json={"choices": [{"message": {"content": '{"reply":"ok","steps":[]}'}}]}
            )

        self.assertEqual(
            request("sk-secret", "test", Event(), httpx.MockTransport(respond)), ("ok", [])
        )

    def test_failures(self):
        for failure in [httpx.ConnectError, httpx.ReadTimeout, Quota]:
            calls = []

            def respond(req):
                calls.append(req)
                if failure == Quota:
                    return httpx.Response(429)
                raise failure("offline")

            with self.assertRaises(failure):
                request("test", "test", Event(), httpx.MockTransport(respond))
            self.assertEqual(len(calls), 1 if failure == Quota else 2)
