"""
Milestone 4 demo: sends model="auto" with a simple question, then with a
code-heavy question, and shows the router picking a DIFFERENT real model
for each -- live, against the real Groq API through your proxy.

Run manually, with the server running:
    python dummy_agent/router_demo.py
"""

from openai import OpenAI

SESSION_ID = "router-demo-session"

client = OpenAI(
    base_url="http://localhost:8000/v1",
    api_key="not-used-but-required-by-the-sdk",
    default_headers={"X-Session-ID": SESSION_ID},
)

examples = [
    ("Simple question", "What's the capital of Italy?"),
    (
        "Code-heavy question",
        "Here's my code:\n```python\ndef add(a, b)\n    return a+b\n```\nWhy doesn't this run?",
    ),
]

for label, content in examples:
    raw = client.chat.completions.with_raw_response.create(
        model="auto",
        messages=[{"role": "user", "content": content}],
    )
    routed_model = raw.headers.get("x-routed-model", "unknown")
    response = raw.parse()
    routing_info = response.model_extra.get("routing", {}) if response.model_extra else {}

    print(f"\n--- {label} ---")
    print(f"Sent: model='auto'")
    print(f"Routed to: {routed_model}")
    print(f"Reason: {routing_info.get('reason', 'n/a')}")
    print(f"Reply (first 100 chars): {response.choices[0].message.content[:100]!r}")

print("\nIf the two requests above show DIFFERENT routed models, routing is working.")