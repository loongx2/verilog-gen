"""
DashScope LLM Client - Interface for Alibaba Cloud DashScope API (qwen3-coder-flash).

Uses the OpenAI-compatible endpoint so the standard `openai` SDK works unchanged.
"""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from openai import OpenAI
    HAS_OPENAI = True
except ImportError:
    HAS_OPENAI = False

_DASHSCOPE_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"


class DashScopeClient:
    """
    Client for interacting with Alibaba DashScope LLMs via the OpenAI-compatible API.

    Supported models (as of 2026-05):
    - qwen3-coder-flash  (default, fast + cheap)
    - qwen-plus, qwen-turbo, etc.

    Thinking tokens are suppressed by default (enable_thinking=False) to reduce
    cost and latency.  Pass thinking=True to enable chain-of-thought output.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        default_model: str = "qwen3-coder-flash",
        temperature: float = 0.7,
        max_tokens: int = 8192,
        thinking: bool = False,
    ):
        if not HAS_OPENAI:
            raise ImportError(
                "openai package not installed. Run: pip install openai"
            )

        self.api_key = api_key or os.getenv("QWEN_API_KEY")
        if not self.api_key:
            raise ValueError(
                "DashScope API key not provided. Set QWEN_API_KEY environment variable."
            )

        self._client = OpenAI(
            api_key=self.api_key,
            base_url=_DASHSCOPE_BASE_URL,
        )
        self.default_model = default_model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.thinking = thinking

    def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        system: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        thinking: Optional[bool] = None,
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
            thinking: Enable chain-of-thought thinking tokens (default: False)

        Returns:
            Generated text response
        """
        model_name = model or self.default_model
        temp = temperature if temperature is not None else self.temperature
        tokens = max_tokens or self.max_tokens
        use_thinking = thinking if thinking is not None else self.thinking

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        extra_body = {"enable_thinking": use_thinking}

        try:
            response = self._client.chat.completions.create(
                model=model_name,
                messages=messages,
                temperature=temp,
                max_tokens=tokens,
                extra_body=extra_body,
            )

            content = response.choices[0].message.content or ""

            # If thinking is enabled the model may prepend <think>...</think> blocks.
            # Strip them so callers always receive clean output.
            if use_thinking and "<think>" in content:
                import re
                content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()

            logger.debug(
                "DashScope response (%d chars, model=%s): %s...",
                len(content), model_name, content[:200],
            )
            return content

        except Exception as e:
            logger.error("DashScope generation failed: %s", e)
            raise

    def check_connection(self) -> bool:
        """Check if the DashScope API is accessible by making a minimal request."""
        try:
            self._client.chat.completions.create(
                model=self.default_model,
                messages=[{"role": "user", "content": "hi"}],
                max_tokens=1,
                extra_body={"enable_thinking": False},
            )
            return True
        except Exception:
            return False

    def list_models(self) -> list[str]:
        """List available DashScope models (returns known models, API has no list endpoint)."""
        return [self.default_model]
