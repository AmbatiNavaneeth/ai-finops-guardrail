"""
Crash-test dummy agent (milestone 2).

Simulates a "stuck" or looping AI agent that keeps sending the exact same
request over and over -- the kind of bug this whole project exists to
protect against. Uses the real OpenAI SDK pointed at our local proxy,
exactly as a real client application would.

NOT part of the automated pytest suite: this makes real calls through your
running proxy, and the first couple of calls (before the guardrail kicks
in) really do reach Groq and cost a tiny amount of real money. Run it
manually, with the server already running in another terminal:

    python dummy_agent/broken_agent.py

Expected output: the first (threshold - 1) identical calls succeed
normally. The next one -- the Nth identical call in a row -- gets
rejected with HTTP 429 and a clear explanation, before it ever reaches
Groq. (With the default threshold of 3, that means calls 1 and 2 succeed,
and call 3 is blocked.)
"""

import openai
from openai import OpenAI

SESSION_ID = "broken-agent-demo-session"

client = OpenAI(
    base_url="http://localhost:8000/v1",
    api_key="not-used-by-the-proxy-but-required-by-the-sdk",
    default_headers={"X-Session-ID": SESSION_ID},
)

# The exact same message, sent repeatedly -- simulating an agent stuck
# re-asking the same thing because it never got (or never understood) an answer.
SAME_MESSAGE = [{"role": "user", "content": "Check the status of task #42."}]

NUMBER_OF_ATTEMPTS = 4  # one more than the default block threshold, to show the block happening

print(f"Session: {SESSION_ID}")
print(f"Sending the SAME request {NUMBER_OF_ATTEMPTS} times in a row...\n")

for attempt in range(1, NUMBER_OF_ATTEMPTS + 1):
    try:
        response = client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=SAME_MESSAGE,
        )
        reply_preview = response.choices[0].message.content[:80]
        print(f"Attempt {attempt}: SUCCESS -- model replied: {reply_preview!r}")
    except openai.APIStatusError as exc:
        error_body = exc.response.json()
        print(f"Attempt {attempt}: BLOCKED -- HTTP {exc.status_code}")
        print(f"  error.type:    {error_body['error']['type']}")
        print(f"  error.message: {error_body['error']['message']}")

print(
    "\nIf you saw a 429 with error.type 'repeated_request_blocked' above, "
    "the guardrail successfully stopped the runaway loop."
)
