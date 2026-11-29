"""
Semantic cache: avoids calling the provider again for requests that are
semantically similar to one we've already answered recently.

DESIGN DECISIONS (read before modifying this file):

1. "Similar" is measured by embedding the request's MESSAGE CONTENT (via
   FastEmbed's all-MiniLM-L6-v2 model, 384-dimensional vectors) and
   comparing cosine similarity. A match must score >= cache_similarity_threshold
   (default 0.90) to count as a hit.

2. Message content similarity is NOT the whole story. Two requests with
   near-identical wording but a DIFFERENT model, or different generation
   parameters (temperature, max_tokens, etc.), can produce very different
   answers. So those parameters are matched EXACTLY, as flat top-level
   payload fields (e.g. "param_model"), while only the message content
   itself is fuzzy-matched via the vector.

3. Caching is deliberately conservative about WHAT gets cached:
   - No `tools`/`tool_choice` requests.
   - No requests with `temperature` above cache_max_temperature_for_eligibility.

4. FAIL OPEN: any error here is logged and treated as a cache miss -- never
   raised, never blocks the request. Deliberately different from
   app/guardrails.py's token budget, which fails CLOSED.

5. Entries expire after cache_ttl_seconds (default 24h). This is checked
   in plain Python AFTER the vector search returns, rather than as a
   database-side filter condition, to keep the query itself simple and
   avoid relying on less-common filter behavior.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass

from app.config import get_settings

logger = logging.getLogger("app.cache")

settings = get_settings()

# all-MiniLM-L6-v2 produces 384-dimensional embeddings. Hardcoded here
# since it's a fixed property of this specific model.
EMBEDDING_DIMENSIONS = 384

# Parameters that must match EXACTLY between a new request and a cached
# entry for it to be eligible as a hit. Message content is handled
# separately via vector similarity, not listed here. Stored as flat,
# prefixed top-level payload fields (param_model, param_temperature, ...)
# rather than nested, to keep Qdrant filtering simple and reliable.
_EXACT_MATCH_PARAM_KEYS = (
    "model", "temperature", "max_tokens", "top_p",
    "presence_penalty", "frequency_penalty", "stop",
)


@dataclass
class CacheResult:
    response_body: dict
    similarity_score: float
    cached_at: float


def is_cache_eligible(payload: dict) -> bool:
    """Returns whether a request is even a CANDIDATE for caching (read or write)."""
    if payload.get("stream"):
        return False  # defensive; streaming is already rejected upstream
    if payload.get("tools") or payload.get("tool_choice"):
        return False
    temperature = payload.get("temperature")
    if temperature is not None and temperature > settings.cache_max_temperature_for_eligibility:
        return False
    return True


def _build_embedding_text(payload: dict) -> str:
    """Turns the message list (including system instructions) into one string for embedding."""
    parts = []
    for message in payload.get("messages", []):
        role = message.get("role", "")
        content = message.get("content", "") or ""
        parts.append(f"{role}: {content}")
    return "\n".join(parts)


def _normalize_param_value(value) -> str:
    """Stringifies a parameter value consistently (including None) for exact-match filtering."""
    return json.dumps(value, sort_keys=True, default=str)


def _build_exact_match_fields(payload: dict) -> dict[str, str]:
    """Flat, prefixed fields like {'param_model': '"openai/gpt-oss-20b"', ...}."""
    return {f"param_{key}": _normalize_param_value(payload.get(key)) for key in _EXACT_MATCH_PARAM_KEYS}


class SemanticCache:
    """
    Wraps a local (embedded, no-server) Qdrant collection plus a FastEmbed
    model. One instance = one Qdrant storage folder.
    """

    def __init__(self, storage_path: str, collection_name: str, embedding_model_name: str, embedder=None):
        self._storage_path = storage_path
        self._collection_name = collection_name
        self._embedding_model_name = embedding_model_name
        self._client = None
        # `embedder`, if provided, is a pre-loaded FastEmbed model to reuse
        # instead of loading a new one. Used by tests to avoid reloading
        # the (slow-ish to initialize) model for every isolated cache
        # instance. Production code (get_cache() below) never passes this.
        self._embedder = embedder
        self._unavailable = False

    def _ensure_ready(self) -> bool:
        """Lazily initializes the Qdrant client/collection and embedding model. Returns True if ready to use."""
        if self._unavailable:
            return False
        if self._client is not None and self._embedder is not None:
            return True
        try:
            from qdrant_client import QdrantClient, models

            client = QdrantClient(path=self._storage_path)
            if not client.collection_exists(self._collection_name):
                client.create_collection(
                    collection_name=self._collection_name,
                    vectors_config=models.VectorParams(
                        size=EMBEDDING_DIMENSIONS, distance=models.Distance.COSINE
                    ),
                )
            self._client = client

            if self._embedder is None:
                from fastembed import TextEmbedding

                self._embedder = TextEmbedding(model_name=self._embedding_model_name)
            return True
        except Exception:
            logger.exception(
                "Semantic cache failed to initialize (Qdrant/FastEmbed). "
                "Caching is now DISABLED for this process; all requests will bypass it."
            )
            self._unavailable = True
            return False

    def _embed(self, text: str) -> list[float]:
        vector = next(iter(self._embedder.embed([text])))
        return vector.tolist()

    def lookup(self, payload: dict) -> CacheResult | None:
        """Returns a CacheResult on a hit, or None on a miss (or if caching is unavailable/ineligible)."""
        if not is_cache_eligible(payload):
            return None
        if not self._ensure_ready():
            return None

        from qdrant_client import models

        try:
            vector = self._embed(_build_embedding_text(payload))
            exact_match = _build_exact_match_fields(payload)

            must_conditions = [
                models.FieldCondition(key=field_key, match=models.MatchValue(value=value))
                for field_key, value in exact_match.items()
            ]

            search_result = self._client.query_points(
                collection_name=self._collection_name,
                query=vector,
                query_filter=models.Filter(must=must_conditions),
                limit=5,  # fetch a few, in case the closest is expired
                score_threshold=settings.cache_similarity_threshold,
                with_payload=True,
            )

            now = time.time()
            for point in search_result.points:
                if point.payload.get("expires_at", 0) >= now:
                    return CacheResult(
                        response_body=point.payload["response_body"],
                        similarity_score=point.score,
                        cached_at=point.payload["created_at"],
                    )
            return None  # every candidate found was expired
        except Exception:
            logger.exception("Semantic cache lookup failed; bypassing cache for this request.")
            return None

    def store(self, payload: dict, response_body: dict) -> None:
        """Stores a response for future cache hits. Silently does nothing on error or ineligibility."""
        if not is_cache_eligible(payload):
            return
        if not self._ensure_ready():
            return

        from qdrant_client import models

        try:
            vector = self._embed(_build_embedding_text(payload))
            now = time.time()
            point_payload = {
                **_build_exact_match_fields(payload),
                "response_body": response_body,
                "created_at": now,
                "expires_at": now + settings.cache_ttl_seconds,
            }
            self._client.upsert(
                collection_name=self._collection_name,
                points=[
                    models.PointStruct(
                        id=str(uuid.uuid4()),
                        vector=vector,
                        payload=point_payload,
                    )
                ],
            )
        except Exception:
            logger.exception("Semantic cache store failed; the response was still returned to the client normally.")


_cache: SemanticCache | None = None


def get_cache() -> SemanticCache:
    """Returns the single, process-wide SemanticCache instance, built from app settings."""
    global _cache
    if _cache is None:
        _cache = SemanticCache(
            storage_path=settings.qdrant_storage_path,
            collection_name=settings.cache_collection_name,
            embedding_model_name=settings.embedding_model_name,
        )
    return _cache