"""
Unit tests for app/cache.py.

NOTE: the first test that actually uses the embedding model will trigger
FastEmbed to download the all-MiniLM-L6-v2 model (~90MB) from the internet
on its very first run on your machine. This is a ONE-TIME download, cached
afterward under your user profile -- subsequent runs (and subsequent test
runs) are fast.

A single SemanticCache instance (module-scoped) is reused across most
tests, pointed at a temporary folder, so the embedding model is only
loaded once for this whole file rather than once per test.
"""

import time

import pytest

from app import cache as cache_module
from app.cache import SemanticCache, is_cache_eligible


@pytest.fixture(scope="module")
def shared_cache(tmp_path_factory):
    storage_path = str(tmp_path_factory.mktemp("qdrant_test_storage"))
    return SemanticCache(
        storage_path=storage_path,
        collection_name="test_collection",
        embedding_model_name=cache_module.settings.embedding_model_name,
    )


def _sample_payload(content: str, model: str = "openai/gpt-oss-20b", temperature: float | None = None) -> dict:
    payload = {"model": model, "messages": [{"role": "user", "content": content}]}
    if temperature is not None:
        payload["temperature"] = temperature
    return payload


# --- Eligibility rules ---

def test_plain_chat_request_is_eligible():
    assert is_cache_eligible(_sample_payload("hello")) is True


def test_tool_calling_request_is_not_eligible():
    payload = _sample_payload("hello")
    payload["tools"] = [{"type": "function", "function": {"name": "lookup"}}]
    assert is_cache_eligible(payload) is False


def test_high_temperature_request_is_not_eligible(monkeypatch):
    monkeypatch.setattr(cache_module.settings, "cache_max_temperature_for_eligibility", 0.2)
    payload = _sample_payload("hello", temperature=0.9)
    assert is_cache_eligible(payload) is False


def test_low_temperature_request_is_still_eligible(monkeypatch):
    monkeypatch.setattr(cache_module.settings, "cache_max_temperature_for_eligibility", 0.2)
    payload = _sample_payload("hello", temperature=0.1)
    assert is_cache_eligible(payload) is True


# --- Actual store/lookup behavior (uses the real embedding model) ---

def test_lookup_on_empty_cache_is_a_miss(shared_cache):
    result = shared_cache.lookup(_sample_payload("What's the capital of Germany?"))
    assert result is None


def test_store_then_lookup_with_near_identical_message_is_a_hit(shared_cache):
    original = _sample_payload("What is the capital city of France?")
    shared_cache.store(original, {"id": "chatcmpl-1", "choices": [{"message": {"content": "Paris"}}]})

    # A slightly reworded but semantically near-identical question.
    similar = _sample_payload("What's the capital of France?")
    result = shared_cache.lookup(similar)

    assert result is not None
    assert result.response_body["choices"][0]["message"]["content"] == "Paris"
    assert result.similarity_score >= cache_module.settings.cache_similarity_threshold


def test_lookup_with_unrelated_message_is_still_a_miss(shared_cache):
    result = shared_cache.lookup(_sample_payload("Write a haiku about the ocean."))
    assert result is None


def test_same_message_but_different_model_is_a_miss(shared_cache):
    original = _sample_payload("What's 7 times 8?", model="openai/gpt-oss-20b")
    shared_cache.store(original, {"id": "chatcmpl-2", "choices": [{"message": {"content": "56"}}]})

    different_model = _sample_payload("What's 7 times 8?", model="llama-3.3-70b-versatile")
    result = shared_cache.lookup(different_model)

    assert result is None  # exact-match params (model) didn't match, even though content is identical


def test_expired_entry_is_not_returned(shared_cache, monkeypatch):
    monkeypatch.setattr(cache_module.settings, "cache_ttl_seconds", 0.05)  # 50ms TTL
    payload = _sample_payload("A question that will expire quickly.")
    shared_cache.store(payload, {"id": "chatcmpl-3", "choices": [{"message": {"content": "answer"}}]})

    time.sleep(0.2)  # let it expire
    result = shared_cache.lookup(payload)
    assert result is None


def test_cache_fails_open_when_storage_is_unusable(tmp_path):
    # Point the "storage path" at a plain FILE (not a directory) that
    # already exists -- Qdrant's local client cannot open that as its
    # storage folder, which reliably triggers an initialization failure.
    broken_path = tmp_path / "not_a_directory.txt"
    broken_path.write_text("this is a file, not a qdrant storage folder")

    broken_cache = SemanticCache(
        storage_path=str(broken_path),
        collection_name="irrelevant",
        embedding_model_name=cache_module.settings.embedding_model_name,
    )

    # Neither call should raise -- both must fail open and act like a miss/no-op.
    assert broken_cache.lookup(_sample_payload("does this crash?")) is None
    broken_cache.store(_sample_payload("does this crash?"), {"id": "x"})  # must not raise