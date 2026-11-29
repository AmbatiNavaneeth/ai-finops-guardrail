"""
Manual, human-run smoke test. NOT part of the automated pytest suite
(it makes a real network call and costs a tiny amount of real money).

Run this yourself, with the server already running in another terminal,
to confirm milestone 1 actually works end-to-end against real Groq:

    python manual_smoke_test.py

It uses the official OpenAI SDK pointed at your local proxy, exactly the
way the final project is meant to be used by client applications.
Requires: pip install openai (not in requirements.txt since the proxy
itself doesn't need it — only this manual script and later the dummy
agent do).
"""

from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:8000/v1",
    api_key="not-used-by-the-proxy-but-required-by-the-sdk",
    default_headers={"X-Session-ID": "manual-smoke-test-session"},
)

response = client.chat.completions.create(
    model="openai/gpt-oss-20b",
    messages=[{"role": "user", "content": "Say 'milestone 1 works' and nothing else."}],
)

print("Model used:", response.model)
print("Reply:", response.choices[0].message.content)
print("Usage:", response.usage)
