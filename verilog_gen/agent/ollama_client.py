"""
Ollama LLM Client - Interface for local LLM inference via Ollama.
"""

import json
import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

try:
    import ollama
    HAS_OLLAMA = True
except ImportError:
    HAS_OLLAMA = False


class OllamaClient:
    """
    Client for interacting with local Ollama LLM instances.
    
    Supports models available through Ollama, optimized for:
    - gemma4:e4b (default)
    - codeqwen, llama3.2, etc.
    """
    
    # Models that support the think=False / /no_think suppression
    _THINKING_MODELS = ("qwen3", "qwq", "deepseek-r1", "deepseek-coder-v2")

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        default_model: str = "gemma4:e4b",
        temperature: float = 0.7,
        max_tokens: int = 16384,
        timeout: int = 120
    ):
        self.base_url = base_url
        self.default_model = default_model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        
        if not HAS_OLLAMA:
            raise ImportError("ollama package not installed. Run: pip install ollama")
        
        self._client = ollama.Client(host=base_url)

    def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        system: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        **kwargs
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

        # Detect reasoning/thinking models and suppress the thinking block.
        # qwen3 and compatible models support think=False in options AND the
        # /no_think prefix in the prompt — use both for maximum reliability.
        is_thinking_model = any(
            name in model_name.lower() for name in self._THINKING_MODELS
        )

        messages = []
        if system:
            messages.append({"role": "system", "content": system})

        effective_prompt = prompt
        if is_thinking_model:
            # /no_think prefix disables chain-of-thought output on qwen3+ models
            effective_prompt = "/no_think\n" + prompt

        messages.append({"role": "user", "content": effective_prompt})

        options: dict = {
            "temperature": temp,
            "num_predict": tokens,
        }
        if is_thinking_model:
            # Ollama passes this to the model's template to suppress <think> blocks
            options["think"] = False

        try:
            response = self._client.chat(
                model=model_name,
                messages=messages,
                options=options,
                timeout=self.timeout,
            )
            
            content = response["message"]["content"]
            # Strip chain-of-thought blocks emitted by reasoning models
            # (qwen3, deepseek-r1, etc.) before returning to the caller.
            content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
            content = re.sub(r"<thinking>.*?</thinking>", "", content, flags=re.DOTALL).strip()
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
        **kwargs
    ) -> dict:
        """
        Generate structured JSON output from the LLM.
        
        Args:
            prompt: The user prompt
            response_format: JSON schema for the expected response
            model: Model to use
            system: System prompt
            
        Returns:
            Parsed JSON response
        """
        model_name = model or self.default_model
        
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        
        try:
            response = self._client.chat(
                model=model_name,
                messages=messages,
                format=response_format,
                options={
                    "temperature": 0.3,  # Lower temperature for structured output
                    "num_predict": self.max_tokens,
                }
            )
            
            content = response["message"]["content"]
            return json.loads(content)
            
        except Exception as e:
            logger.error(f"Structured LLM generation failed: {e}")
            raise

    def check_connection(self) -> bool:
        """Check if Ollama server is running and accessible."""
        try:
            self._client.list()
            return True
        except Exception:
            return False

    def list_models(self) -> list[str]:
        """List available models in Ollama."""
        try:
            response = self._client.list()
            # Newer ollama Python client returns ListResponse with .models attribute
            if hasattr(response, 'models'):
                return [m.model for m in response.models]
            # Fallback for older dict-based response
            return [m["name"] for m in response.get("models", [])]
        except Exception:
            return []
