"""SQLite local. Camada de repositorio isolada para migrar para Supabase depois."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from src.config import DB_PATH
from src.models import Item

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    source        TEXT NOT NULL,
    external_id   TEXT NOT NULL,
    url           TEXT NOT NULL,
    title         TEXT,
    text          TEXT,
    author        TEXT,
    metrics_json  TEXT,
    score         REAL DEFAULT 0,
    created_at    TEXT,
    first_seen_at TEXT NOT NULL,
    UNIQUE (source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_items_url ON items(url);

CREATE TABLE IF NOT EXISTS alerts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id    INTEGER NOT NULL REFERENCES items(id),
    channel    TEXT NOT NULL,            -- sniper | radar
    message    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'sent',  -- queued | sent | failed
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id   INTEGER NOT NULL REFERENCES alerts(id),
    action     TEXT NOT NULL,            -- posted | saved | ignored
    note       TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, path=DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # --- itens -------------------------------------------------------------
    def item_seen(self, source: str, external_id: str, url: str | None = None) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM items WHERE source=? AND external_id=?", (source, external_id)
        ).fetchone()
        if row:
            return True
        if url:
            return self.conn.execute("SELECT 1 FROM items WHERE url=?", (url,)).fetchone() is not None
        return False

    def save_item(self, item: Item) -> int:
        self.conn.execute(
            """INSERT INTO items (source, external_id, url, title, text, author,
                                  metrics_json, score, created_at, first_seen_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(source, external_id) DO UPDATE SET
                 score=excluded.score, metrics_json=excluded.metrics_json""",
            (
                item.source, item.external_id, item.url, item.title, item.text, item.author,
                json.dumps(item.metrics, default=str), item.score,
                item.created_at.isoformat() if item.created_at else None, _now(),
            ),
        )
        self.conn.commit()
        return self.conn.execute(
            "SELECT id FROM items WHERE source=? AND external_id=?", (item.source, item.external_id)
        ).fetchone()["id"]

    # --- alertas e feedback --------------------------------------------------
    def log_alert(self, item_id: int, channel: str, message: str, status: str = "sent") -> int:
        cur = self.conn.execute(
            "INSERT INTO alerts (item_id, channel, message, status, created_at) VALUES (?,?,?,?,?)",
            (item_id, channel, message, status, _now()),
        )
        self.conn.commit()
        return cur.lastrowid

    def log_feedback(self, alert_id: int, action: str, note: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO feedback (alert_id, action, note, created_at) VALUES (?,?,?,?)",
            (alert_id, action, note, _now()),
        )
        self.conn.commit()

    # --- chave/valor (cache de ids de usuarios etc.) -------------------------
    def kv_get(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def kv_set(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO kv (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.conn.commit()
