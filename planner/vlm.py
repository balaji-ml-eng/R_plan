
"""TerraPlot AI waterfall provider controller."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logger = logging.getLogger(__name__)


class AIProviderError(RuntimeError):
    pass


def parse_response(content: str) -> dict:
    content = content.strip()

    if content.startswith("```"):
        content = content.split("\n", 1)[-1]
        content = content.rsplit("```", 1)[0].strip()

    result = json.loads(content)

    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")

    if not isinstance(result.get("actions"), list):
        raise ValueError("Invalid actions list")

    if not isinstance(result.get("reply"), str):
        raise ValueError("Invalid reply")

    return result


def ask_qwen(system: str, user: str) -> dict:
    api_key = os.getenv("GROQ_API_KEY")
    model = os.getenv("PRIMARY_VLM", "qwen/qwen3.8-27b")
    timeout = float(os.getenv("PRIMARY_AI_TIMEOUT", "30"))

    if not api_key:
        raise AIProviderError("Groq API key is missing")

    response = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.1,
            "reasoning_effort": "none",
            "max_completion_tokens": 4096,
        },
        timeout=timeout,
    )

    response.raise_for_status()

    content = response.json()["choices"][0]["message"]["content"]

    return parse_response(content)


def ask_gemma(system: str, user: str) -> dict:
    api_key = os.getenv("GOOGLE_API_KEY")
    model = os.getenv("SECONDARY_VLM", "gemma-4-31b-it")
    timeout = float(os.getenv("SECONDARY_AI_TIMEOUT", "90"))

    if not api_key:
        raise AIProviderError("Google API key is missing")

    response = httpx.post(
        f"https://generativelanguage.googleapis.com/"
        f"v1beta/models/{model}:generateContent",
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
        json={
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": system + "\n\n" + user}
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 4096,
            },
        },
        timeout=timeout,
    )

    response.raise_for_status()

    parts = response.json()["candidates"][0]["content"]["parts"]

    content = "".join(
        part.get("text", "")
        for part in parts
        if not part.get("thought", False)
    )

    return parse_response(content)


def ask_ai(system: str, user: str) -> dict:
    fallback_enabled = (
        os.getenv("AI_FALLBACK_ENABLED", "true").lower()
        == "true"
    )

    providers = [("qwen", ask_qwen)]

    if fallback_enabled:
        providers.append(("gemma", ask_gemma))

    for name, provider in providers:
        try:
            result = provider(system, user)

            logger.info("TerraPlot AI provider: %s", name)

            return {
                **result,
                "provider": name,
            }

        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
            AIProviderError,
        ) as exc:
            logger.warning(
                "AI provider %s failed: %s",
                name,
                type(exc).__name__,
            )

    raise AIProviderError(
        "TerraPlot AI providers are currently unavailable."
    )
