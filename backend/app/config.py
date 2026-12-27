"""
Centralized configuration for the whole backend.

Why this file exists:
Every other module (database, provider, future guardrails/cache/router)
needs configuration values like API keys, base URLs, and timeouts.
Instead of scattering `os.environ.get(...)` calls everywhere, we load
everything once here into a typed `Settings` object. This gives us:
  - Validation at startup (fail fast if something required is missing)
  - Autocomplete / type checking in editors
  - One obvious place to look when you need to know "what can I configure?"

`pydantic-settings` automatically reads from environment variables AND
from a `.env` file in the working directory (loaded via python-dotenv
under the hood), with environment variables taking priority over `.env`.
"""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # --- Provider configuration ---
    # Base URL of the OpenAI-compatible provider we forward requests to.
    # Kept configurable (not hardcoded to Groq) so we can swap providers later
    # without touching code, per the "extensible provider interface" goal.
    target_base_url: str = "https://api.groq.com/openai/v1"

    # Provider API key. NEVER logged, NEVER returned to the client.
    llm_api_key: str = ""

    # How long we wait for the provider before giving up. Kept short and
    # configurable so a slow provider can't hang the proxy indefinitely.
    provider_timeout_seconds: float = 30.0

    # --- App server configuration ---
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    # Comma-separated origins allowed to call this API from a browser
    # (the React dashboard, in later milestones). Stored as a raw string
    # and split into a list via the `cors_origins_list` property below,
    # because env vars are always strings.
    cors_origins: str = "http://localhost:5173"

    # --- Database configuration ---
    database_url: str = "sqlite:///./finops.db"

    # --- Session guardrails (milestone 2) ---
    # Max tokens (estimated + actual, combined) a single session may consume
    # before new requests are blocked with HTTP 429.
    session_token_budget: int = 10_000

    # How many times IN A ROW the exact same request must appear for a
    # session before it gets blocked as a likely runaway loop.
    repeated_request_block_threshold: int = 3

    # The time window (seconds) within which those repeats must occur to
    # count. Repeats spread out past this window don't trigger a block.
    repeated_request_window_seconds: float = 60.0

    # A session with no activity for this many seconds is considered
    # expired and its state (fingerprint history, token usage) is cleared,
    # giving it a fresh budget if reused.
    session_expiry_seconds: float = 3600.0

    # How often (seconds) the background cleanup task sweeps for expired
    # sessions. Independent of session_expiry_seconds itself.
    session_cleanup_interval_seconds: float = 300.0
    
    
    # --- Semantic cache (milestone 3) ---
    # Folder where Qdrant's local (embedded, no-server) storage lives.
    qdrant_storage_path: str = "./qdrant_storage"

    # Qdrant collection name for cached chat completions.
    cache_collection_name: str = "chat_completions_cache"

    # FastEmbed model used to turn message text into vectors for similarity
    # search. 384-dimensional output.
    embedding_model_name: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Minimum cosine similarity (0-1) for a cached entry to count as a hit.
    cache_similarity_threshold: float = 0.90

    # How long (seconds) a cached entry stays valid before being treated as
    # expired (and no longer returned, even if otherwise a good match).
    cache_ttl_seconds: float = 86_400.0  # 24 hours

    # Requests with a `temperature` ABOVE this value are considered too
    # non-deterministic to cache safely (high temperature = "give me a
    # different answer each time", which defeats the point of caching).
    cache_max_temperature_for_eligibility: float = 0.2
    
    
    # --- Model router (milestone 4) ---
    # Master on/off switch for routing.
    router_enabled: bool = True

    # The special `model` value a client sends to OPT IN to routing. Any
    # other explicit model name is always honored as-is -- routing never
    # overrides a client's explicit choice.
    router_auto_trigger_model: str = "auto"

    # The model used for prompts classified as "simple".
    router_simple_model: str = "openai/gpt-oss-20b"

    # The model used for prompts classified as "complex" (long and/or code-heavy).
    router_complex_model: str = "openai/gpt-oss-120b"

    # A prompt (combined message text) longer than this many characters is
    # classified as "complex", regardless of content.
    router_complexity_char_threshold: int = 600
    
    
    # --- Pricing / cost estimation (milestone 5) ---
    # Per-model pricing, in dollars per MILLION tokens. These are Groq's
    # published rates for these two specific models as of when this was
    # written -- provider pricing changes over time, so verify current
    # rates at https://console.groq.com/docs/models before trusting this
    # for anything beyond rough estimates.
    model_pricing: dict[str, dict[str, float]] = {
        "openai/gpt-oss-20b": {"input_per_million": 0.075, "output_per_million": 0.30},
        "openai/gpt-oss-120b": {"input_per_million": 0.15, "output_per_million": 0.60},
    }

    # Fallback price for any model not listed in model_pricing above.
    default_input_price_per_million: float = 0.20
    default_output_price_per_million: float = 0.80
    
    # --- Production hardening (milestone 7) ---
    # If empty, /api/metrics and /api/logs are OPEN to anyone who can
    # reach them -- an insecure default meant for local development only.
    admin_api_key: str = ""

    # Per-client-IP request-volume limiter for /v1/chat/completions,
    # separate from (and in addition to) the per-session token budget.
    rate_limit_enabled: bool = True
    rate_limit_requests_per_minute: int = 60
    rate_limit_window_seconds: float = 60.0

    # "text" (human-readable, default) or "json" (machine-parseable, for
    # log aggregation tools in a real deployment).
    log_format: str = "text"
    

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """
    Returns a cached Settings instance.

    Using lru_cache means the .env file / environment is only read once per
    process, and every part of the app that calls get_settings() gets the
    exact same object — important once we add things like in-memory session
    state that depend on consistent config.
    """
    return Settings()
