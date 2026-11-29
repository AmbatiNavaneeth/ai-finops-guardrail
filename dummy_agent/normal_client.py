"""
Normal client (milestone 2).

Demonstrates the opposite case from broken_agent.py: a legitimate client
sending several DIFFERENT requests under one session should never be
blocked, since each request has a different fingerprint and the guardrail
only reacts to EXACT repeats of the same request.

NOT part of the automated pytest suite -- makes real calls through your
running proxy to real Groq. Run it manually, with the server running:

    python dummy_agent/normal_client.py
"""

from openai import OpenAI

SESSION_ID = "normal-client-demo-session"

client = OpenAI(
    base_url="http://localhost:8000/v1",
    api_key="not-used-by-the-proxy-but-required-by-the-sdk",
    default_headers={"X-Session-ID": SESSION_ID},
)

questions = [
    "What's 2 + 2?",
    "What's the capital of France?",
    "Say the word 'milestone' once, and nothing else.",
]

print(f"Session: {SESSION_ID}")
print(f"Sending {len(questions)} DIFFERENT requests in a row...\n")

for i, question in enumerate(questions, start=1):
    response = client.chat.completions.create(
        model="openai/gpt-oss-20b",
        messages=[{"role": "user", "content": question}],
    )
    print(f"Request {i} ({question!r}):")
    print(f"  -> {response.choices[0].message.content!r}\n")

print("All requests succeeded -- legitimate variety was never blocked by the guardrail.")
