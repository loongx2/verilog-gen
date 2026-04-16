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
    
    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        default_model: str = "gemma4:e4b",
        temperature: float = 0.7,
        max_tokens: int = 4096,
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
        
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        
        try:
            response = self._client.chat(
                model=model_name,
                messages=messages,
                options={
                    "temperature": temp,
                    "num_predict": tokens,
                }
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
