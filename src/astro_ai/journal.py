from datetime import datetime, timezone
from uuid import uuid4

from pydantic import BaseModel

from astro_ai.db import Database


class PredictionEntry(BaseModel):
    prediction_id: str
    user_id: str
    category: str
    statement: str
    outcome_accurate: bool | None = None
    user_notes: str | None = None


class PredictionJournal:
    """SQLite-backed Prediction Accuracy Journal."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def log_prediction(self, user_id: str, category: str, statement: str) -> PredictionEntry:
        pid = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO predictions (prediction_id, user_id, category, statement, created_at) VALUES (?, ?, ?, ?, ?)",
                (pid, user_id, category, statement, now),
            )
        return PredictionEntry(
            prediction_id=pid,
            user_id=user_id,
            category=category,
            statement=statement,
        )

    def record_outcome(self, prediction_id: str, user_id: str, accurate: bool, notes: str) -> PredictionEntry:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM predictions WHERE prediction_id = ? AND user_id = ?", (prediction_id, user_id),
            ).fetchone()
            if not row:
                raise KeyError(f"Prediction {prediction_id} not found")
            conn.execute(
                "UPDATE predictions SET outcome_accurate = ?, user_notes = ? WHERE prediction_id = ? AND user_id = ?",
                (1 if accurate else 0, notes, prediction_id, user_id),
            )
            return PredictionEntry(
                prediction_id=row["prediction_id"],
                user_id=row["user_id"],
                category=row["category"],
                statement=row["statement"],
                outcome_accurate=accurate,
                user_notes=notes,
            )

    def get_accuracy_rate(self, user_id: str) -> float:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT outcome_accurate FROM predictions WHERE user_id = ? AND outcome_accurate IS NOT NULL",
                (user_id,),
            ).fetchall()
        if not rows:
            return 0.0
        hits = sum(1 for r in rows if r["outcome_accurate"] == 1)
        return round((hits / len(rows)) * 100.0, 2)
