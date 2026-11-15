"""SQLite learner records — distinct kinds, revision, deletion, deduplication."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any


VALID_KINDS = {"preference", "goal", "report", "journal"}
PERSISTENCE_VALUES = {"durable", "session"}


class LearnerStore:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        # Ephemeral session records are never durable; clear any legacy rows.
        self._session_records: dict[str, list[dict[str, Any]]] = {}
        self._init_schema()

    def _session_bucket(self, user_id: str, session_id: str | None) -> list[dict[str, Any]]:
        key = f"{user_id}::{session_id or 'default'}"
        return self._session_records.setdefault(key, [])

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS learner_records (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                verbatim_text TEXT NOT NULL,
                normalized_value TEXT,
                source_message_id TEXT NOT NULL,
                scope_piece_id TEXT,
                persistence TEXT NOT NULL,
                use_permission INTEGER NOT NULL DEFAULT 1,
                idempotency_key TEXT UNIQUE,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1,
                deleted_at REAL
            );
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS idx_user_kind ON learner_records(user_id, kind);")
        # Deliberately remove legacy persisted session rows on startup without touching durable rows.
        cur.execute("DELETE FROM learner_records WHERE persistence='session'")
        self._conn.commit()

    def save(
        self,
        user_id: str,
        kind: str,
        verbatim_text: str,
        normalized_value: str | None,
        source_message_id: str,
        idempotency_key: str | None = None,
        scope_piece_id: str | None = None,
        persistence: str = "durable",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if kind not in VALID_KINDS:
            raise ValueError(f"invalid kind {kind!r}")
        if persistence not in PERSISTENCE_VALUES:
            raise ValueError(f"invalid persistence {persistence!r}")
        if not verbatim_text or not verbatim_text.strip():
            raise ValueError("verbatim_text must be non-empty")
        # Session records are ephemeral: kept in memory, isolated by user+session, never SQLite.
        if persistence == "session":
            bucket = self._session_bucket(user_id, session_id)
            if idempotency_key:
                for r in bucket:
                    if r.get("idempotency_key") == idempotency_key and r.get("user_id") == user_id and r.get("deleted_at") is None:
                        d = dict(r)
                        d["_created"] = False
                        return d
            rec_id = f"rec_{uuid.uuid4().hex[:12]}"
            now = time.time()
            rec = {
                "id": rec_id,
                "user_id": user_id,
                "kind": kind,
                "verbatim_text": verbatim_text,
                "normalized_value": normalized_value,
                "source_message_id": source_message_id,
                "scope_piece_id": scope_piece_id,
                "persistence": "session",
                "session_id": session_id or "default",
                "use_permission": 1,
                "idempotency_key": idempotency_key,
                "created_at": now,
                "updated_at": now,
                "revision": 1,
                "deleted_at": None,
            }
            bucket.append(rec)
            d = dict(rec)
            d["_created"] = True
            return d
        # Durable records persisted in SQLite.
        if idempotency_key:
            cur = self._conn.cursor()
            cur.execute("SELECT * FROM learner_records WHERE idempotency_key=? AND user_id=? AND deleted_at IS NULL", (idempotency_key, user_id))
            row = cur.fetchone()
            if row is not None:
                d = dict(row)
                d["_created"] = False
                return d
        rec_id = f"rec_{uuid.uuid4().hex[:12]}"
        now = time.time()
        cur = self._conn.cursor()
        try:
            cur.execute(
                "INSERT INTO learner_records (id,user_id,kind,verbatim_text,normalized_value,source_message_id,scope_piece_id,persistence,use_permission,idempotency_key,created_at,updated_at,revision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rec_id, user_id, kind, verbatim_text, normalized_value, source_message_id, scope_piece_id, persistence, 1, idempotency_key, now, now, 1),
            )
            self._conn.commit()
        except sqlite3.IntegrityError as exc:
            if idempotency_key:
                cur.execute("SELECT * FROM learner_records WHERE idempotency_key=? AND user_id=? AND deleted_at IS NULL", (idempotency_key, user_id))
                row = cur.fetchone()
                if row is not None:
                    d = dict(row)
                    d["_created"] = False
                    return d
                # If only a deleted row holds the key, insert a new row with a fresh key suffix to allow new visible record.
                cur.execute("INSERT INTO learner_records (id,user_id,kind,verbatim_text,normalized_value,source_message_id,scope_piece_id,persistence,use_permission,idempotency_key,created_at,updated_at,revision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (rec_id, user_id, kind, verbatim_text, normalized_value, source_message_id, scope_piece_id, persistence, 1, None, now, now, 1),
                )
                self._conn.commit()
            else:
                raise ValueError(str(exc)) from exc
        cur.execute("SELECT * FROM learner_records WHERE id=?", (rec_id,))
        d = dict(cur.fetchone())
        d["_created"] = True
        return d

    def read(self, user_id: str, scope: str = "all", session_id: str | None = None) -> list[dict[str, Any]]:
        def _scope_ok(r: dict[str, Any]) -> bool:
            if scope == "preferences":
                return r.get("kind") == "preference"
            if scope == "reports":
                return r.get("kind") == "report"
            if scope == "journal":
                return r.get("kind") == "journal"
            return True
        out: list[dict[str, Any]] = []
        cur = self._conn.cursor()
        if scope == "all":
            cur.execute("SELECT * FROM learner_records WHERE user_id=? AND deleted_at IS NULL AND use_permission=1 ORDER BY created_at DESC", (user_id,))
        elif scope == "preferences":
            cur.execute("SELECT * FROM learner_records WHERE user_id=? AND kind='preference' AND deleted_at IS NULL AND use_permission=1 ORDER BY created_at DESC", (user_id,))
        elif scope == "reports":
            cur.execute("SELECT * FROM learner_records WHERE user_id=? AND kind='report' AND deleted_at IS NULL AND use_permission=1 ORDER BY created_at DESC", (user_id,))
        elif scope == "journal":
            cur.execute("SELECT * FROM learner_records WHERE user_id=? AND kind='journal' AND deleted_at IS NULL AND use_permission=1 ORDER BY created_at DESC", (user_id,))
        else:
            cur.execute("SELECT * FROM learner_records WHERE user_id=? AND deleted_at IS NULL AND use_permission=1 ORDER BY created_at DESC", (user_id,))
        out.extend(dict(r) for r in cur.fetchall())
        # Include ephemeral session records for this user+session only.
        bucket = self._session_records.get(f"{user_id}::{session_id or 'default'}", [])
        for r in bucket:
            if r.get("user_id") != user_id or r.get("deleted_at") is not None or not r.get("use_permission", 1):
                continue
            if not _scope_ok(r):
                continue
            out.append(dict(r))
        out.sort(key=lambda r: r.get("created_at", 0), reverse=True)
        return out

    def revise(self, user_id: str, record_id: str, new_text: str, session_id: str | None = None) -> dict[str, Any]:
        # Session records
        for bucket in (self._session_records.get(f"{user_id}::{session_id or 'default'}", []),):
            for r in bucket:
                if r.get("id") == record_id and r.get("user_id") == user_id and r.get("deleted_at") is None:
                    r["verbatim_text"] = new_text
                    r["updated_at"] = time.time()
                    r["revision"] = int(r.get("revision", 1)) + 1
                    return dict(r)
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM learner_records WHERE id=? AND user_id=?", (record_id, user_id))
        row = cur.fetchone()
        if row is None or row["deleted_at"] is not None:
            raise KeyError(record_id)
        now = time.time()
        cur.execute("UPDATE learner_records SET verbatim_text=?, updated_at=?, revision=revision+1 WHERE id=?", (new_text, now, record_id))
        self._conn.commit()
        cur.execute("SELECT * FROM learner_records WHERE id=?", (record_id,))
        return dict(cur.fetchone())

    def delete(self, user_id: str, record_id: str, session_id: str | None = None) -> None:
        for bucket in (self._session_records.get(f"{user_id}::{session_id or 'default'}", []),):
            for r in bucket:
                if r.get("id") == record_id and r.get("user_id") == user_id and r.get("deleted_at") is None:
                    r["deleted_at"] = time.time()
                    r["updated_at"] = time.time()
                    r["idempotency_key"] = None
                    return
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM learner_records WHERE id=? AND user_id=?", (record_id, user_id))
        row = cur.fetchone()
        if row is None or row["deleted_at"] is not None:
            raise KeyError(record_id)
        now = time.time()
        cur.execute("UPDATE learner_records SET deleted_at=?, updated_at=?, idempotency_key=NULL WHERE id=?", (now, now, record_id))
        self._conn.commit()

    def exclude(self, user_id: str, record_id: str, use_permission: bool, session_id: str | None = None) -> dict[str, Any]:
        for bucket in (self._session_records.get(f"{user_id}::{session_id or 'default'}", []),):
            for r in bucket:
                if r.get("id") == record_id and r.get("user_id") == user_id:
                    r["use_permission"] = 1 if use_permission else 0
                    return dict(r)
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM learner_records WHERE id=? AND user_id=?", (record_id, user_id))
        row = cur.fetchone()
        if row is None:
            raise KeyError(record_id)
        cur.execute("UPDATE learner_records SET use_permission=? WHERE id=?", (1 if use_permission else 0, record_id))
        self._conn.commit()
        cur.execute("SELECT * FROM learner_records WHERE id=?", (record_id,))
        return dict(cur.fetchone())

    def reset_session(self, user_id: str | None = None, session_id: str | None = None) -> None:
        # Clear ephemeral (session-scoped) learner records for user/session.
        # Durable records and other sessions are preserved.
        if user_id is None and session_id is None:
            self._session_records.clear()
            return
        if user_id is None:
            # clear all buckets matching session_id suffix
            keys = [k for k in list(self._session_records.keys()) if k.endswith(f"::{session_id or 'default'}")]
            for k in keys:
                self._session_records.pop(k, None)
            return
        if session_id is None:
            keys = [k for k in list(self._session_records.keys()) if k.startswith(f"{user_id}::")]
            for k in keys:
                self._session_records.pop(k, None)
            return
        self._session_records.pop(f"{user_id}::{session_id or 'default'}", None)

    def clear_session(self, user_id: str | None = None, session_id: str | None = None) -> None:
        self.reset_session(user_id, session_id)

    def clear_ephemeral_records(self, user_id: str | None = None, session_id: str | None = None) -> None:
        self.reset_session(user_id, session_id)

    def close(self) -> None:
        self._conn.close()
