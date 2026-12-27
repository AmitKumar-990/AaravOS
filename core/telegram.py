import sqlite3
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Owner:
    user: int
    chat: int

    def __post_init__(self):
        if (
            type(self.user) is not int
            or type(self.chat) is not int
            or min(self.user, self.chat) <= 0
        ):
            raise ValueError("Private numeric IDs required")

    def accept(
        self, db: sqlite3.Connection, update: dict, *, now: float | None = None
    ) -> str:
        """Inbound checks only. Caller must obtain updates from authenticated polling."""
        try:
            current = time.time() if now is None else now
            uid = update["update_id"]
            msg = update["message"]
            sender = msg["from"]
            chat = msg["chat"]
            body = msg["text"]
            sent = msg["date"]
            if (
                type(uid) is not int
                or uid < 0
                or type(sent) is not int
                or not 0 <= current - sent < 120
                or type(sender["id"]) is not int
                or type(chat["id"]) is not int
                or sender["id"] != self.user
                or sender["is_bot"] is not False
                or chat["type"] != "private"
                or chat["id"] != self.chat
                or "forward_origin" in msg
                or "via_bot" in msg
                or type(body) is not str
                or not 1 <= len(body) <= 4000
            ):
                raise PermissionError
        except (KeyError, TypeError):
            raise PermissionError from None
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS telegram(owner INTEGER PRIMARY KEY, last INTEGER, at REAL)"
            )
            row = db.execute("SELECT last,at FROM telegram WHERE owner=?", (self.user,)).fetchone()
            if row and (uid <= row[0] or (body != "/stopall" and current - row[1] < 2)):
                raise PermissionError
            db.execute(
                "INSERT OR REPLACE INTO telegram VALUES(?,?,?)", (self.user, uid, current)
            )
        return body
