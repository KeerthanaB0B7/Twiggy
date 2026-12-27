"""Gemini wrapper for the agent graph (google-genai 3.x async API).

Verified against the installed SDK: client.aio.models.generate_content(model, contents,
config) with types.Tool(function_declarations=[...]); responses carry
candidates[0].content with text and/or function_call parts.
"""
from __future__ import annotations

from google import genai
from google.genai import types


class GeminiLLM:
    def __init__(self, model: str, api_key: str):
        self.model = model
        # Real per-call token counts (used by evals/run.py for cost reporting).
        self.usage_log: list[dict] = []
        # Retries with exponential backoff for rate limits / transient server errors.
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=120_000,  # ms: a hung connection must not stall a request forever
                retry_options=types.HttpRetryOptions(
                    attempts=4,
                    initial_delay=1.0,
                    exp_base=2.0,
                    http_status_codes=[429, 500, 502, 503],
                )
            ),
        )

    async def complete(self, system_prompt: str, contents: list[types.Content], declarations: list) -> types.Content:
        """One model turn: returns a Content with role='model' (text and/or function calls)."""
        response = await self._client.aio.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                tools=[types.Tool(function_declarations=declarations)] if declarations else None,
                temperature=0.3,
            ),
        )
        usage = getattr(response, "usage_metadata", None)
        if usage is not None:
            self.usage_log.append(
                {
                    "input_tokens": usage.prompt_token_count or 0,
                    "output_tokens": usage.candidates_token_count or 0,
                    "total_tokens": usage.total_token_count or 0,
                }
            )
        if not response.candidates:
            raise RuntimeError("Gemini returned no candidates")
        content = response.candidates[0].content
        if content is None:
            raise RuntimeError("Gemini returned an empty content")
        return content


def content_text(content: types.Content) -> str:
    return "".join(part.text for part in (content.parts or []) if part.text).strip()


def function_calls(content: types.Content) -> list[types.FunctionCall]:
    return [part.function_call for part in (content.parts or []) if part.function_call is not None]