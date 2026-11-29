"""
Token estimation using tiktoken.

IMPORTANT: this is a FALLBACK/ESTIMATE, used only to reserve budget BEFORE
we know the provider's actual usage. Once the provider responds with real
usage numbers, those are always preferred and used to reconcile the
session's token budget (see app/guardrails.py). This module's output
should never be presented to a user as an exact, measured value.

We use OpenAI's cl100k_base encoding as a reasonable general-purpose
approximation. Groq's actual models (Llama, GPT-OSS, etc.) use their own
tokenizers, which may count differently, which is exactly why this is an
estimate and not a precise count.
"""

from __future__ import annotations

import tiktoken

_ENCODING_NAME = "cl100k_base"
_PER_MESSAGE_OVERHEAD_TOKENS = 4  # rough allowance for role/formatting tokens


def estimate_tokens_for_messages(messages: list[dict]) -> int:
    """
    Returns an estimated token count for a list of OpenAI-style chat
    messages. Falls back to a crude character-based estimate if tiktoken
    itself can't load its encoding (e.g. no cached vocab data available),
    rather than crashing the request path over an estimate.
    """
    try:
        encoding = tiktoken.get_encoding(_ENCODING_NAME)
    except Exception:
        total_chars = sum(len(str(m.get("content") or "")) for m in messages)
        return max(1, total_chars // 4)

    total = 0
    for message in messages:
        content = message.get("content") or ""
        total += len(encoding.encode(str(content)))
        total += _PER_MESSAGE_OVERHEAD_TOKENS
    return total
