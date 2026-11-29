"""
Milestone 3 demo: asks the SAME question twice and shows the semantic
cache skipping the second real Groq call -- with actual timing and the
X-Cache-Status header, so you can see it happen, not just take it on faith.

Run manually, with the server running:
    python dummy_agent/cache_savings_demo.py
"""

import time

from openai import OpenAI

SESSION_ID = "cache-savings-demo-session"

client = OpenAI(
    base_url="http://localhost:8000/v1",
    api_key="not-used-but-required-by-the-sdk",
    default_headers={"X-Session-ID": SESSION_ID},
)

question = {"role": "user", "content": "Explain briefly what a semantic cache is."}

print("Asking the SAME question twice...\n")

for attempt in (1, 2):
    start = time.time()
    raw = client.chat.completions.with_raw_response.create(
        model="openai/gpt-oss-20b",
        messages=[question],
    )
    elapsed = time.time() - start
    cache_status = raw.headers.get("x-cache-status", "unknown")
    response = raw.parse()

    print(f"Call {attempt}: X-Cache-Status={cache_status}   time={elapsed:.2f}s")
    print(f"  Reply: {response.choices[0].message.content[:100]!r}\n")

print("If call 2 shows HIT and was much faster, the cache just saved a real Groq call (and real cost).")