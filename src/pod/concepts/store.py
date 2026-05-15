"""Concept candidate CRUD with optional pgvector similarity search."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from ulid import ULID

from pod.db import concept_candidates, concept_scores


def _candidate_id() -> str:
    return f"candidate:{ULID()}"


def _score_id() -> str:
    return f"score:{ULID()}"


async def add_candidate(
    db_session: Any,
    *,
    store_id: str,
    concept_text: str,
    tags: list[str] | None = None,
    source: str = "manual",
    metadata: dict[str, Any] | None = None,
) -> str:
    candidate_id = _candidate_id()
    await db_session.execute(
        concept_candidates.insert().values(
            candidate_id=candidate_id,
            store_id=store_id,
            concept_text=concept_text,
            tags=tags or [],
            source=source,
            status="pending",
            metadata=metadata or {},
        )
    )
    await db_session.commit()
    return candidate_id


async def get_candidate(db_session: Any, candidate_id: str) -> dict[str, Any] | None:
    result = await db_session.execute(
        select(concept_candidates).where(
            concept_candidates.c.candidate_id == candidate_id
        )
    )
    row = result.mappings().first()
    return dict(row) if row else None


async def list_candidates(
    db_session: Any,
    *,
    store_id: str,
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    q = (
        select(concept_candidates)
        .where(concept_candidates.c.store_id == store_id)
        .order_by(concept_candidates.c.created_at.desc())
        .limit(limit)
    )
    if status:
        q = q.where(concept_candidates.c.status == status)
    rows = (await db_session.execute(q)).mappings().all()
    return [dict(r) for r in rows]


async def update_candidate_status(
    db_session: Any,
    candidate_id: str,
    status: str,
) -> None:
    await db_session.execute(
        concept_candidates.update()
        .where(concept_candidates.c.candidate_id == candidate_id)
        .values(status=status)
    )
    await db_session.commit()


async def store_embedding(
    db_session: Any,
    candidate_id: str,
    embedding: list[float],
) -> None:
    """Store a vector embedding for a concept candidate."""
    await db_session.execute(
        concept_candidates.update()
        .where(concept_candidates.c.candidate_id == candidate_id)
        .values(embedding=embedding)
    )
    await db_session.commit()


async def find_similar(
    db_session: Any,
    *,
    store_id: str,
    embedding: list[float],
    limit: int = 5,
    min_distance: float = 0.15,
) -> list[dict[str, Any]]:
    """Cosine similarity search using pgvector <=> operator.

    Returns candidates within min_distance cosine distance of the query embedding.
    Falls back to empty list if pgvector is unavailable.
    """
    try:
        sql = """
            SELECT *, embedding <=> :embedding AS distance
            FROM concept_candidates
            WHERE store_id = :store_id
              AND embedding IS NOT NULL
              AND embedding <=> :embedding < :min_distance
            ORDER BY embedding <=> :embedding
            LIMIT :limit
        """
        result = await db_session.execute(
            sql,
            {
                "embedding": embedding,
                "store_id": store_id,
                "min_distance": min_distance,
                "limit": limit,
            },
        )
        rows = result.mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        return []


async def add_score(
    db_session: Any,
    *,
    candidate_id: str,
    scored_by: str,
    score: float,
    confidence: float,
    rationale: str,
    tags_suggested: list[str] | None = None,
) -> str:
    score_id = _score_id()
    await db_session.execute(
        concept_scores.insert().values(
            score_id=score_id,
            candidate_id=candidate_id,
            scored_by=scored_by,
            score=score,
            confidence=confidence,
            rationale=rationale,
            tags_suggested=tags_suggested or [],
        )
    )
    await db_session.execute(
        concept_candidates.update()
        .where(concept_candidates.c.candidate_id == candidate_id)
        .values(status="scored", scored_at=datetime.now(timezone.utc))
    )
    await db_session.commit()
    return score_id


async def get_scores(
    db_session: Any,
    candidate_id: str,
) -> list[dict[str, Any]]:
    rows = (
        (
            await db_session.execute(
                select(concept_scores)
                .where(concept_scores.c.candidate_id == candidate_id)
                .order_by(concept_scores.c.created_at.desc())
            )
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]
