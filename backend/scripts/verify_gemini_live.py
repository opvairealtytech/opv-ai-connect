"""Explicitly authorized, bounded live Gemini smoke verification.

Run only when explicitly approved by the operator:
  GEMINI_API_KEY=... AI_LLM_MODEL=gemini-2.5-flash python -m scripts.verify_gemini_live
"""

from __future__ import annotations

import asyncio
import getpass
import os
import sys

from app.ai.provider import GeminiProvider, LLMProviderError


async def _main() -> int:
    api_key = os.environ.get("GEMINI_API_KEY") or getpass.getpass(
        "Enter GEMINI_API_KEY (hidden): "
    )
    if not api_key.strip():
        print("GEMINI_API_KEY is required.", file=sys.stderr)
        return 2
    model = os.environ.get("AI_LLM_MODEL", "gemini-2.5-flash").strip()

    provider = GeminiProvider(
        api_key=api_key.strip(),
        model=model,
        timeout_seconds=15.0,
        max_retries=1,
    )
    try:
        result = await provider.generate(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an OPV AI Connect receptionist. "
                        "Reply concisely in one sentence."
                    ),
                },
                {
                    "role": "user",
                    "content": "Hello, I want to enquire about your business services.",
                },
            ],
            tools=[],
            max_output_tokens=150,
        )
        print(
            {
                "status": "ok",
                "provider": result.provider,
                "model": result.model,
                "usage": result.usage.model_dump(),
                "interest_classification": result.outcome.interest_classification,
                "reply_length": len(result.reply),
            }
        )
        return 0
    except LLMProviderError as exc:
        print({"status": "error", "detail": str(exc)}, file=sys.stderr)
        return 1
    finally:
        await provider.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
