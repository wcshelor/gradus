"""Revision-bound fingering annotations.

Separate from free-text learner memory (`LearnerStore`) and from source score
data. Records are per-user, per-piece, per-score-revision, and note-linked.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

VALID_HANDS = {"left", "right", "unresolved"}
VALID_HAND_PROVENANCE = {"learner", "source_convention", "staff_default", "unresolved"}
VALID_ORIGINS = {"source", "learner", "model"}
VALID_STATES = {"proposed", "accepted", "dismissed", "active"}


class FingeringAnnotationError(ValueError):
    pass


class StaleRevisionError(FingeringAnnotationError):
    pass


class UnknownNoteError(FingeringAnnotationError):
    pass


class FingeringStore:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS fingering_annotations (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                piece_id TEXT,
                score_revision TEXT NOT NULL,
                source_note_id TEXT NOT NULL,
                semantic_event_id TEXT,
                hand TEXT NOT NULL,
                finger INTEGER,
                hand_provenance TEXT NOT NULL,
                origin TEXT NOT NULL,
                state TEXT NOT NULL,
                model_id TEXT,
                method TEXT,
                confidence REAL,
                reason TEXT,
                alternates TEXT NOT NULL DEFAULT '[]',
                user_note TEXT,
                created_by TEXT,
                idempotency_key TEXT UNIQUE,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                annotation_revision INTEGER NOT NULL DEFAULT 1,
                deleted_at REAL
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS fingering_annotation_history (
                id TEXT PRIMARY KEY,
                annotation_id TEXT NOT NULL,
                snapshot TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fg_user_rev ON fingering_annotations(user_id, score_revision);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fg_user_note ON fingering_annotations(user_id, source_note_id);")
        self._conn.commit()

    # ---------- helpers ----------

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["alternates"] = json.loads(d.get("alternates") or "[]")
        except (json.JSONDecodeError, TypeError):
            d["alternates"] = []
        return d

    def _validate_common(
        self,
        hand: str,
        finger: int | None,
        hand_provenance: str,
        origin: str,
        state: str,
    ) -> None:
        if hand not in VALID_HANDS:
            raise FingeringAnnotationError(f"invalid hand {hand!r}")
        if finger is not None and finger not in (1, 2, 3, 4, 5):
            raise FingeringAnnotationError(f"invalid finger {finger!r}")
        if hand_provenance not in VALID_HAND_PROVENANCE:
            raise FingeringAnnotationError(f"invalid hand_provenance {hand_provenance!r}")
        if origin not in VALID_ORIGINS:
            raise FingeringAnnotationError(f"invalid origin {origin!r}")
        if state not in VALID_STATES:
            raise FingeringAnnotationError(f"invalid state {state!r}")

    def _check_stale(self, record_revision: str, current_score_revision: str | None) -> None:
        if current_score_revision is not None and record_revision != current_score_revision:
            raise StaleRevisionError(
                f"annotation bound to stale score revision {record_revision!r} (current {current_score_revision!r})"
            )

    def _check_note(self, source_note_id: str, valid_source_note_ids: set[str] | None) -> None:
        if valid_source_note_ids is not None and source_note_id not in valid_source_note_ids:
            raise UnknownNoteError(f"unknown source note id {source_note_id!r}")

    def _snapshot(self, row: sqlite3.Row) -> str:
        return json.dumps(self._row_to_dict(row), default=str)

    def _push_history(self, annotation_id: str, row: sqlite3.Row) -> None:
        cur = self._conn.cursor()
        cur.execute(
            "INSERT INTO fingering_annotation_history (id, annotation_id, snapshot, created_at) VALUES (?,?,?,?)",
            (f"hist_{uuid.uuid4().hex[:12]}", annotation_id, self._snapshot(row), time.time()),
        )
        self._conn.commit()

    # ---------- create ----------

    def create(
        self,
        user_id: str,
        score_revision: str,
        source_note_id: str,
        hand: str = "unresolved",
        finger: int | None = None,
        hand_provenance: str = "unresolved",
        origin: str = "learner",
        state: str = "active",
        piece_id: str | None = None,
        semantic_event_id: str | None = None,
        alternates: list[str] | None = None,
        user_note: str | None = None,
        model_id: str | None = None,
        method: str | None = None,
        confidence: float | None = None,
        reason: str | None = None,
        idempotency_key: str | None = None,
        valid_source_note_ids: set[str] | None = None,
        current_score_revision: str | None = None,
    ) -> dict[str, Any]:
        self._validate_common(hand, finger, hand_provenance, origin, state)
        self._check_note(source_note_id, valid_source_note_ids)
        effective_current = current_score_revision if current_score_revision is not None else score_revision
        self._check_stale(score_revision, effective_current)

        alternates = list(alternates or [])
        # idempotency
        if idempotency_key:
            cur = self._conn.cursor()
            cur.execute("SELECT * FROM fingering_annotations WHERE idempotency_key=? AND user_id=? AND deleted_at IS NULL", (idempotency_key, user_id))
            row = cur.fetchone()
            if row is not None:
                d = self._row_to_dict(row)
                d["_created"] = False
                return d

        # deactivate existing active in same note/hand context when adding a new active
        if state == "active":
            cur = self._conn.cursor()
            cur.execute(
                "UPDATE fingering_annotations SET state='proposed', updated_at=?, annotation_revision=annotation_revision+1 WHERE user_id=? AND score_revision=? AND source_note_id=? AND hand=? AND state='active' AND deleted_at IS NULL",
                (time.time(), user_id, score_revision, source_note_id, hand),
            )
            self._conn.commit()

        ann_id = f"fg_{uuid.uuid4().hex[:12]}"
        now = time.time()
        cur = self._conn.cursor()
        try:
            cur.execute(
                """INSERT INTO fingering_annotations
                (id,user_id,piece_id,score_revision,source_note_id,semantic_event_id,hand,finger,hand_provenance,origin,state,model_id,method,confidence,reason,alternates,user_note,created_by,idempotency_key,created_at,updated_at,annotation_revision)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ann_id,
                    user_id,
                    piece_id,
                    score_revision,
                    source_note_id,
                    semantic_event_id,
                    hand,
                    finger,
                    hand_provenance,
                    origin,
                    state,
                    model_id,
                    method,
                    confidence,
                    reason,
                    json.dumps(alternates),
                    user_note,
                    user_id,
                    idempotency_key,
                    now,
                    now,
                    1,
                ),
            )
            self._conn.commit()
        except sqlite3.IntegrityError as exc:
            if idempotency_key:
                cur.execute("SELECT * FROM fingering_annotations WHERE idempotency_key=? AND user_id=? AND deleted_at IS NULL", (idempotency_key, user_id))
                row = cur.fetchone()
                if row is not None:
                    d = self._row_to_dict(row)
                    d["_created"] = False
                    return d
            raise FingeringAnnotationError(str(exc)) from exc
        cur.execute("SELECT * FROM fingering_annotations WHERE id=?", (ann_id,))
        d = self._row_to_dict(cur.fetchone())
        d["_created"] = True
        return d

    # aliases
    add = create
    save = create

    def list(
        self,
        user_id: str,
        score_revision: str | None = None,
        source_note_id: str | None = None,
        state: str | None = None,
        origin: str | None = None,
        include_deleted: bool = False,
    ) -> list[dict[str, Any]]:
        cur = self._conn.cursor()
        clauses = ["user_id=?"]
        params: list[Any] = [user_id]
        if not include_deleted:
            clauses.append("deleted_at IS NULL")
        if score_revision is not None:
            clauses.append("score_revision=?")
            params.append(score_revision)
        if source_note_id is not None:
            clauses.append("source_note_id=?")
            params.append(source_note_id)
        if state is not None:
            clauses.append("state=?")
            params.append(state)
        if origin is not None:
            clauses.append("origin=?")
            params.append(origin)
        where = " AND ".join(clauses)
        cur.execute(f"SELECT * FROM fingering_annotations WHERE {where} ORDER BY created_at DESC", params)
        return [self._row_to_dict(r) for r in cur.fetchall()]

    read = list
    list_annotations = list

    def get(self, user_id: str, annotation_id: str) -> dict[str, Any] | None:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM fingering_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
        row = cur.fetchone()
        if row is None:
            return None
        return self._row_to_dict(row)

    def update(
        self,
        user_id: str,
        annotation_id: str,
        current_score_revision: str | None = None,
        valid_source_note_ids: set[str] | None = None,
        **fields: Any,
    ) -> dict[str, Any]:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM fingering_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
        row = cur.fetchone()
        if row is None or row["deleted_at"] is not None:
            raise KeyError(annotation_id)
        rec = self._row_to_dict(row)
        self._check_stale(rec["score_revision"], current_score_revision if current_score_revision is not None else rec["score_revision"])
        # validate fields if provided
        new_hand = fields.get("hand", rec["hand"])
        new_finger = fields.get("finger", rec["finger"])
        new_prov = fields.get("hand_provenance", rec["hand_provenance"])
        new_origin = fields.get("origin", rec["origin"])
        new_state = fields.get("state", rec["state"])
        self._validate_common(new_hand, new_finger, new_prov, new_origin, new_state)
        if "source_note_id" in fields and fields["source_note_id"] is not None:
            self._check_note(fields["source_note_id"], valid_source_note_ids)
        # push history
        self._push_history(annotation_id, row)

        # deactivate active context if becoming active
        if new_state == "active" and not (rec["state"] == "active" and rec["hand"] == new_hand and rec["source_note_id"] == fields.get("source_note_id", rec["source_note_id"])):
            target_note = fields.get("source_note_id", rec["source_note_id"])
            cur.execute(
                "UPDATE fingering_annotations SET state='proposed', updated_at=?, annotation_revision=annotation_revision+1 WHERE user_id=? AND score_revision=? AND source_note_id=? AND hand=? AND state='active' AND deleted_at IS NULL AND id<>?",
                (time.time(), user_id, rec["score_revision"], target_note, new_hand, annotation_id),
            )
            self._conn.commit()

        # build update
        allowed = {
            "piece_id",
            "semantic_event_id",
            "source_note_id",
            "hand",
            "finger",
            "hand_provenance",
            "origin",
            "state",
            "model_id",
            "method",
            "confidence",
            "reason",
            "user_note",
        }
        sets = []
        params: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "alternates":
                sets.append("alternates=?")
                params.append(json.dumps(list(value or [])))
            else:
                sets.append(f"{key}=?")
                params.append(value)
        if "alternates" in fields:
            if "alternates=?" not in sets:
                sets.append("alternates=?")
                params.append(json.dumps(list(fields["alternates"] or [])))
        sets.append("updated_at=?")
        params.append(time.time())
        sets.append("annotation_revision=annotation_revision+1")
        sql = f"UPDATE fingering_annotations SET {', '.join(sets)} WHERE id=?"
        params.append(annotation_id)
        cur.execute(sql, params)
        self._conn.commit()
        cur.execute("SELECT * FROM fingering_annotations WHERE id=?", (annotation_id,))
        return self._row_to_dict(cur.fetchone())

    revise = update

    def delete(self, user_id: str, annotation_id: str, current_score_revision: str | None = None) -> None:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM fingering_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
        row = cur.fetchone()
        if row is None or row["deleted_at"] is not None:
            raise KeyError(annotation_id)
        rec = self._row_to_dict(row)
        self._check_stale(rec["score_revision"], current_score_revision if current_score_revision is not None else rec["score_revision"])
        self._push_history(annotation_id, row)
        now = time.time()
        cur.execute("UPDATE fingering_annotations SET deleted_at=?, updated_at=?, idempotency_key=NULL WHERE id=?", (now, now, annotation_id))
        self._conn.commit()

    remove = delete

    def accept_proposal(self, user_id: str, annotation_id: str, current_score_revision: str | None = None) -> dict[str, Any]:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM fingering_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
        row = cur.fetchone()
        if row is None or row["deleted_at"] is not None:
            raise KeyError(annotation_id)
        rec = self._row_to_dict(row)
        self._check_stale(rec["score_revision"], current_score_revision if current_score_revision is not None else rec["score_revision"])
        self._push_history(annotation_id, row)
        now = time.time()
        cur.execute(
            "UPDATE fingering_annotations SET state='accepted', updated_at=?, annotation_revision=annotation_revision+1 WHERE id=?",
            (now, annotation_id),
        )
        self._conn.commit()
        cur.execute("SELECT * FROM fingering_annotations WHERE id=?", (annotation_id,))
        return self._row_to_dict(cur.fetchone())

    accept = accept_proposal

    def undo(self, user_id: str, annotation_id: str) -> dict[str, Any] | None:
        # Restore most recent history snapshot if available.
        cur = self._conn.cursor()
        cur.execute(
            "SELECT * FROM fingering_annotation_history WHERE annotation_id=? ORDER BY created_at DESC LIMIT 1",
            (annotation_id,),
        )
        hist = cur.fetchone()
        if hist is not None:
            snapshot = json.loads(hist["snapshot"])
            # remove history entry
            cur.execute("DELETE FROM fingering_annotation_history WHERE id=?", (hist["id"],))
            self._conn.commit()
            # if annotation exists, restore fields; else recreate
            cur.execute("SELECT * FROM fingering_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
            row = cur.fetchone()
            if row is not None:
                # restore mutable fields from snapshot
                sets = []
                params: list[Any] = []
                for key in ("hand", "finger", "hand_provenance", "origin", "state", "source_note_id", "semantic_event_id", "user_note", "deleted_at"):
                    if key in snapshot:
                        sets.append(f"{key}=?")
                        params.append(snapshot[key])
                sets.append("updated_at=?")
                params.append(time.time())
                sets.append("annotation_revision=annotation_revision+1")
                params.append(annotation_id)
                cur.execute(f"UPDATE fingering_annotations SET {', '.join(sets)} WHERE id=?", params)
                self._conn.commit()
            else:
                # recreate from snapshot
                snap = dict(snapshot)
                snap["id"] = annotation_id
                snap["user_id"] = user_id
                snap.setdefault("alternates", [])
                snap["alternates"] = json.dumps(snap.get("alternates") or [])
                snap.setdefault("annotation_revision", 1)
                snap["created_at"] = snap.get("created_at", time.time())
                snap["updated_at"] = time.time()
                cols = list(snap.keys())
                placeholders = ",".join("?" for _ in cols)
                cur.execute(
                    f"INSERT INTO fingering_annotations ({','.join(cols)}) VALUES ({placeholders})",
                    [snap[c] for c in cols],
                )
                self._conn.commit()
            cur.execute("SELECT * FROM fingering_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
            r = cur.fetchone()
            return self._row_to_dict(r) if r is not None else None

        # No history: undo acceptance -> proposed; undelete if deleted.
        cur.execute("SELECT * FROM fingering_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
        row = cur.fetchone()
        if row is None:
            return None
        rec = self._row_to_dict(row)
        if rec.get("deleted_at") is not None:
            now = time.time()
            cur.execute("UPDATE fingering_annotations SET deleted_at=NULL, updated_at=? WHERE id=?", (now, annotation_id))
            self._conn.commit()
        elif rec.get("state") in ("accepted", "active"):
            now = time.time()
            cur.execute("UPDATE fingering_annotations SET state='proposed', updated_at=? WHERE id=?", (now, annotation_id))
            self._conn.commit()
        cur.execute("SELECT * FROM fingering_annotations WHERE id=? AND user_id=?", (annotation_id, user_id))
        r = cur.fetchone()
        return self._row_to_dict(r) if r is not None else None

    revert = undo

    def close(self) -> None:
        self._conn.close()


# Aliases for alternate naming.
FingeringAnnotationStore = FingeringStore
