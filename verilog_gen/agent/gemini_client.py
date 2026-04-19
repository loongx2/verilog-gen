"""
Gemini LLM Client - Interface for Google Gemini API.
"""

import json
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from google import genai
    from google.genai import types
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False


class GeminiClient:
    """
    Client for interacting with Google Gemini LLM via the Gen AI SDK.

    Supports models such as:
    - gemini-2.5-flash (default)
    - gemini-2.5-flash, gemini-2.5-flash-lite, etc.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        default_model: str = "gemini-2.5-flash",
        temperature: float = 0.7,
        max_tokens: int = 8192,
        thinking_budget: int = 1024,
    ):
        if not HAS_GENAI:
            raise ImportError(
                "google-genai package not installed. Run: pip install google-genai"
            )

        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            raise ValueError(
                "Google API key not provided. Set GOOGLE_API_KEY environment variable."
            )

        self._client = genai.Client(api_key=self.api_key)
        self.default_model = default_model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.thinking_budget = thinking_budget

    def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        system: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> str:
        """
        Generate text from the LLM.

        Args:
            prompt: The user prompt
            model: Model to use (overrides default)
            system: System prompt
            temperature: Sampling temperature
            max_tokens: Maximum tokens to generate

        Returns:
            Generated text response
        """
        model_name = model or self.default_model
        temp = temperature if temperature is not None else self.temperature
        tokens = max_tokens or self.max_tokens

        config = types.GenerateContentConfig(
            temperature=temp,
            max_output_tokens=tokens,
            system_instruction=system,
            thinking_config=types.ThinkingConfig(thinking_budget=self.thinking_budget),
        )

        try:
            response = self._client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=config,
            )

            # Detect output truncation and auto-retry with doubled token limit
            if (
                response.candidates
                and response.candidates[0].finish_reason
            ):
                from google.genai import types as _t
                reason = response.candidates[0].finish_reason
                if reason == _t.FinishReason.MAX_TOKENS and tokens < 16384:
                    new_tokens = min(tokens * 2, 16384)
                    logger.warning(
                        "Gemini output truncated (MAX_TOKENS at %d) — "
                        "retrying with %d", tokens, new_tokens,
                    )
                    config2 = types.GenerateContentConfig(
                        temperature=temp,
                        max_output_tokens=new_tokens,
                        system_instruction=system,
                        thinking_config=types.ThinkingConfig(thinking_budget=self.thinking_budget),
                    )
                    response = self._client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=config2,
                    )

            content = response.text
            logger.debug(f"LLM response ({len(content)} chars): {content[:200]}...")
            return content
        except Exception as e:
            logger.error(f"LLM generation failed: {e}")
            raise

    def generate_structured(
        self,
        prompt: str,
        response_format: dict,
        model: Optional[str] = None,
        system: Optional[str] = None,
        **kwargs,
    ) -> dict:
        """
        Generate structured JSON output from the LLM.

        Args:
            prompt: The user prompt
            response_format: JSON schema hint (informational)
            model: Model to use
            system: System prompt

        Returns:
            Parsed JSON response
        """
        json_prompt = (
            prompt
            + "\n\nRespond with valid JSON only, no markdown code fences or extra text."
        )

        raw = self.generate(
            prompt=json_prompt,
            model=model,
            system=system,
            temperature=0.3,
        )

        # Strip markdown fences if present
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```", 2)[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.rsplit("```", 1)[0].strip()

        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            logger.error(f"Structured LLM generation failed to parse JSON: {e}")
            raise

    def check_connection(self) -> bool:
        """Check if the Gemini API is accessible."""
        try:
            list(self._client.models.list())
            return True
        except Exception:
            return False

    def list_models(self) -> list[str]:
        """List available Gemini models."""
        try:
            return [m.name for m in self._client.models.list()]
        except Exception:
            return []
