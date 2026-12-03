from collections import Counter
from datetime import date
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.db import DatabaseOperationError, with_tenant_tx
from app.core.quota import token_quota_lease
from app.modules.kb_chat.service import (
from psycopg import AsyncConnection
    build_xml_isolated_prompt,
    normalize_query_text,
    retrieve_grounded_chunks,
    route_and_generate_reply,
)


class UnansweredQueryObservation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    query_text: str = Field(min_length=1, max_length=1000)
    embedding: list[float] | None = None


class GeneratedDraftSummary(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    draft_id: UUID
    question_cluster: str
    source_query_count: int = Field(ge=1)
    status: str


def cluster_unanswered_queries(
    observations: list[UnansweredQueryObservation],
    min_cluster_size: int = 2,
) -> list[tuple[str, int, list[float] | None]]:
    if min_cluster_size < 1:
        raise ValueError("min_cluster_size must be >= 1")

    normalized_counts: Counter[str] = Counter()
    representative_embeddings: dict[str, list[float] | None] = {}

    for obs in observations:
        norm = normalize_query_text(obs.query_text)
        if not norm:
            continue
        normalized_counts[norm] += 1
        if norm not in representative_embeddings and obs.embedding:
            representative_embeddings[norm] = obs.embedding

    clusters: list[tuple[str, int, list[float] | None]] = []
    for cluster_key, count in normalized_counts.most_common():
        if count >= min_cluster_size:
            clusters.append((cluster_key, count, representative_embeddings.get(cluster_key)))
    return clusters


async def _insert_draft_row(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    tenant_id: UUID,
    question_cluster: str,
    proposed_answer: str,
    source_query_count: int,
) -> UUID:
    sql = """
        INSERT INTO kb_drafts (
            tenant_id,
            question_cluster,
            proposed_answer,
            source_query_count,
            status
        )
        VALUES (%s, %s, %s, %s, 'DRAFT')
        RETURNING id;
    """
    try:
        async with with_tenant_tx(pool, tenant_id) as conn:
            cursor = await conn.execute(
                sql,
                (str(tenant_id), question_cluster, proposed_answer, source_query_count),
            )
            row = await cursor.fetchone()
    except PsycopgError as exc:
        raise DatabaseOperationError("Failed to insert kb_drafts entry") from exc

    if row is None:
        raise DatabaseOperationError("No id returned when inserting kb_drafts row")
    return UUID(str(row["id"]))


async def generate_nightly_kb_drafts_for_tenant(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    settings: Settings,
    tenant_id: UUID,
    kb_version: int,
    observations: list[UnansweredQueryObservation],
    period_start: date,
    min_cluster_size: int = 2,
    estimated_tokens_per_draft: int = 900,
) -> list[GeneratedDraftSummary]:
    clustered = cluster_unanswered_queries(
        observations=observations,
        min_cluster_size=min_cluster_size,
    )
    if not clustered:
        return []

    created: list[GeneratedDraftSummary] = []
    for question_cluster, query_count, cluster_embedding in clustered:
        chunks = (
            await retrieve_grounded_chunks(
                pool=pool,
                tenant_id=tenant_id,
                kb_version=kb_version,
                embedding=cluster_embedding,
                limit=3,
            )
            if cluster_embedding
            else []
        )

        # Reserve quota atomically before calling external LLM providers so nightly
        # batch synthesis respects hard token limits and releases reservations on error.
        async with token_quota_lease(
            pool=pool,
            tenant_id=tenant_id,
            period_start=period_start,
            estimated_tokens=estimated_tokens_per_draft,
            max_estimated_tokens=settings.max_estimated_tokens_per_request,
        ) as usage_holder:
            prompt_context = build_xml_isolated_prompt(
                chunks=chunks,
                user_message=f"Draft a concise factual KB response for recurring gap: {question_cluster}",
            )
            answer_text, actual_tokens, _ = await route_and_generate_reply(
                settings=settings,
                chunks=chunks,
                user_message=prompt_context,
                require_complex_reasoning=False,
            )
            usage_holder[0] = actual_tokens

        draft_id = await _insert_draft_row(
            pool=pool,
            tenant_id=tenant_id,
            question_cluster=question_cluster,
            proposed_answer=answer_text,
            source_query_count=query_count,
        )
        created.append(
            GeneratedDraftSummary(
                draft_id=draft_id,
                question_cluster=question_cluster,
                source_query_count=query_count,
                status="DRAFT",
            )
        )

    return created