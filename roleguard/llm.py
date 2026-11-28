"""Which AI platform, model and key the agent uses.

Every platform below offers an OpenAI-compatible chat API, so one client covers all of
them. A setting is a plain dict: {"base_url", "api_key", "models": [first choice, fallbacks...]}.
The key comes from the screen (kept in the browser session only) or from the .env file.
"""
import json

from openai import OpenAI, RateLimitError

from .config import load_env

PLATFORMS = {
    "Google Gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "key_help": "Free key from aistudio.google.com",
        "example": "gemini-3.5-flash",
    },
    "OpenAI (GPT)": {
        "base_url": "https://api.openai.com/v1",
        "key_help": "Key from platform.openai.com",
        "example": "a GPT model name",
    },
    "Anthropic (Claude)": {
        "base_url": "https://api.anthropic.com/v1/",
        "key_help": "Key from console.anthropic.com",
        "example": "claude-sonnet-5-5",
    },
    "xAI (Grok)": {
        "base_url": "https://api.x.ai/v1",
        "key_help": "Key from console.x.ai",
        "example": "a Grok model name",
    },
    "Groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "key_help": "Free key from console.groq.com",
        "example": "a model name from the Groq console",
    },
}


def from_env() -> dict | None:
    """The setting from the .env file, or None when no key is configured there."""
    env = load_env()
    if not all(env.get(k) for k in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL")):
        return None
    return {"base_url": env["LLM_BASE_URL"], "api_key": env["LLM_API_KEY"],
            "models": [m.strip() for m in env["LLM_MODEL"].split(",") if m.strip()]}


def make(platform: str, api_key: str, model: str) -> dict:
    return {"base_url": PLATFORMS[platform]["base_url"], "api_key": api_key.strip(),
            "models": [m.strip() for m in model.split(",") if m.strip()]}


def client(llm: dict) -> OpenAI:
    # Free tiers answer 429 when the per-minute limit is hit; the SDK waits and retries.
    # The timeout stops a hung request from freezing the screen.
    return OpenAI(api_key=llm["api_key"], base_url=llm["base_url"], max_retries=3, timeout=90)


def list_models(llm: dict) -> list[str]:
    """Model names this key can use, as the platform reports them."""
    return sorted(m.id.removeprefix("models/") for m in client(llm).models.list())


EXPLAIN_PROMPT = """You are RoleGuard, an access-impact reviewer for an Odoo ERP/CRM system.

Someone changed the access setup of a live application. You are given the measured \
difference between two access probes (before and after), in which a script logged in as \
each role and recorded what it can really open, edit, delete and create, plus the access \
rules that were added, removed or modified in between.

Write a short Markdown report for a project manager:
1. Verdict: one line starting with SAFE, RISK or BROKEN.
2. Who is affected: one line per affected role, with the before and after numbers.
3. Why it happened: tie the differences to the rule changes listed, in two or three \
sentences. In Odoo a record rule with no group applies to everyone and is AND-ed with the \
others, while rules that share a group are OR-ed.
4. What to change in the application's settings to keep the intended effect and remove \
the side effects.
Judge against the stated intent when one is given. Use the role names and numbers exactly \
as given, and state nothing about access that the data does not show."""


def explain(llm: dict, comparison: dict, intent: str) -> str:
    """One model call that turns a measured comparison into a plain-language report.
    When a model has reached its usage limit, the next one in the list is tried."""
    messages = [
        {"role": "system", "content": EXPLAIN_PROMPT},
        {"role": "user", "content": f"Intent of the change: {intent or 'not given'}. "
                                    f"Measured comparison: {json.dumps(comparison)}"},
    ]
    for position, model in enumerate(llm["models"]):
        try:
            response = client(llm).chat.completions.create(model=model, messages=messages)
            return (response.choices[0].message.content or "").strip()
        except RateLimitError:
            if position == len(llm["models"]) - 1:
                raise
