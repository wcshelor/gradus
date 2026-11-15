"""Difficulty annotations — learner's subjective marks distinct from detector facts.

Separate from durable learner profile records (store.py) and from analysis output.
Score remains authoritative; annotations are per-user, per-revision, selection-scoped.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any


class DifficultyAnnotationError(ValueError):
    pass


class DifficultyStore:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        # reuse same file as LearnerStore if path same — share connection? keep independent
        self.db_path = str(db_path)
        # If db_path is :memory:, each store gets its own DB — fine for tests
        # For file path, allow shared file via sqlite
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS difficulty_annotations (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                score_revision TEXT NOT NULL,
                selection_handle TEXT NOT NULL,
                start TEXT NOT NULL,
                end TEXT NOT NULL,
                canonical_measure_ids TEXT NOT NULL,
                target_occurrence_id TEXT,
                target_component_id TEXT,
                verbatim_text TEXT NOT NULL,
                normalized_kind TEXT,
                basis TEXT NOT NULL,
                idempotency_key TEXT UNIQUE,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                deleted_at REAL
            );
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS idx_diff_user_rev ON difficulty_annotations(user_id, score_revision);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_diff_user_sel ON difficulty_annotations(user_id, selection_handle);")
        self._conn.commit()

    def flag(
        self,
        user_id: str,
        score_revision: str,
        selection_handle: str,
        start: str,
        end: str,
        canonical_measure_ids: list[str],
        verbatim_text: str,
        normalized_kind: str | None = None,
        target_occurrence_id: str | None = None,
        target_component_id: str | None = None,
        basis: str = "subjective",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        if not verbatim_text or not verbatim_text.strip():
            raise DifficultyAnnotationError("verbatim_text must be non-empty")
        if basis not in ("subjective", "detector_grounded"):
            raise DifficultyAnnotationError(f"invalid basis {basis!r}")
        if idempotency_key:
            cur = self._conn.cursor()
            cur.execute("SELECT * FROM difficulty_annotations WHERE idempotency_key=? AND user_id=?", (idempotency_key, user_id))
            row = cur.fetchone()
            if row is not None:
                d = dict(row)
                d["canonical_measure_ids"] = json.loads(d["canonical_measure_ids"])
                d["_created"] = False
                return d
        ann_id = f"diff_{uuid.uuid4().hex[:12]}"
        now = time.time()
        cur = self._conn.cursor()
        try:
            cur.execute(
                "INSERT INTO difficulty_annotations (id,user_id,score_revision,selection_handle,start,end,canonical_measure_ids,target_occurrence_id,target_component_id,verbatim_text,normalized_kind,basis,idempotency_key,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ann_id,
                    user_id,
                    score_revision,
                    selection_handle,
                    start,
                    end,
                    json.dumps(canonical_measure_ids),
                    target_occurrence_id,
                    target_component_id,
                    verbatim_text,
                    normalized_kind,
                    basis,
                    idempotency_key,
                    now,
                    now,
                ),
            )
            self._conn.commit()
        except sqlite3.IntegrityError as exc:
            if idempotency_key:
                cur.execute("SELECT * FROM difficulty_annotations WHERE idempotency_key=? AND user_id=?", (idempotency_key, user_id))
                row = cur.fetchone()
                if row is not None:
                    d = dict(row)
                    d["canonical_measure_ids"] = json.loads(d["canonical_measure_ids"])
                    d["_created"] = False
                    return d
            raise DifficultyAnnotationError(str(exc)) from exc
        cur.execute("SELECT * FROM difficulty_annotations WHERE id=?", (ann_id,))
        row = cur.fetchone()
        d = dict(row)
        d["canonical_measure_ids"] = json.loads(d["canonical_measure_ids"])
        d["_created"] = True
        return d

    def read(self, user_id: str, score_revision: str | None = None, selection_handle: str | None = None) -> list[dict[str, Any]]:
        cur = self._conn.cursor()
        clauses = ["user_id=?", "deleted_at IS NULL"]
        params: list[Any] = [user_id]
        if score_revision is not None:
            clauses.append("score_revision=?")
            params.append(score_revision)
        if selection_handle is not None:
            clauses.append("selection_handle=?")
            params.append(selection_handle)
        where = " AND ".join(clauses)
        cur.execute(f"SELECT * FROM difficulty_annotations WHERE {where} ORDER BY created_at DESC", params)
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["canonical_measure_ids"] = json.loads(d["canonical_measure_ids"])
            out.append(d)
        return out

    def delete(self, user_id: str, annotation_id: str) -> None:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM difficulty_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
        row = cur.fetchone()
        if row is None or row["deleted_at"] is not None:
            raise KeyError(annotation_id)
        now = time.time()
        cur.execute("UPDATE difficulty_annotations SET deleted_at=?, updated_at=?, idempotency_key=NULL WHERE id=?", (now, now, annotation_id))
        self._conn.commit()

    def revise(self, user_id: str, annotation_id: str, new_verbatim: str, new_kind: str | None = None) -> dict[str, Any]:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM difficulty_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
        row = cur.fetchone()
        if row is None or row["deleted_at"] is not None:
            raise KeyError(annotation_id)
        now = time.time()
        if new_kind is not None:
            cur.execute("UPDATE difficulty_annotations SET verbatim_text=?, normalized_kind=?, updated_at=? WHERE id=?", (new_verbatim, new_kind, now, annotation_id))
        else:
            cur.execute("UPDATE difficulty_annotations SET verbatim_text=?, updated_at=? WHERE id=?", (new_verbatim, now, annotation_id))
        self._conn.commit()
        cur.execute("SELECT * FROM difficulty_annotations WHERE id=?", (annotation_id,))
        d = dict(cur.fetchone())
        d["canonical_measure_ids"] = json.loads(d["canonical_measure_ids"])
        return d

    def close(self) -> None:
        self._conn.close()
