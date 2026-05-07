"""
Cloud Client Factory — selects between Gemini and DashScope (qwen3-coder-flash).

Usage:
    from verilog_gen.agent.cloud_client import make_cloud_client

    client = make_cloud_client("gemini",      api_key=..., default_model="gemini-2.5-flash")
    client = make_cloud_client("qwen3-coder-flash", api_key=..., default_model="qwen3-coder-flash-latest")

Both returned objects expose the same interface:
    client.generate(prompt, model=None, system=None, temperature=None, max_tokens=None) -> str
"""

from typing import Optional, Union


def make_cloud_client(
    provider: str,
    api_key: Optional[str] = None,
    default_model: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: int = 8192,
    **kwargs,
) -> Union["GeminiClient", "DashScopeClient"]:  # noqa: F821
    """
    Factory that returns the appropriate cloud LLM client.

    Args:
        provider:      "gemini" or "qwen3-coder-flash"
        api_key:       API key (falls back to env vars per client)
        default_model: Model name override (uses each client's default if None)
        temperature:   Sampling temperature
        max_tokens:    Max output tokens
        **kwargs:      Additional kwargs forwarded to the client constructor

    Returns:
        GeminiClient or DashScopeClient instance

    Raises:
        ValueError: If provider is not recognised
    """
    provider = provider.strip().lower()

    if provider == "gemini":
        from verilog_gen.agent.gemini_client import GeminiClient
        init_kwargs = dict(
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        if api_key is not None:
            init_kwargs["api_key"] = api_key
        if default_model is not None:
            init_kwargs["default_model"] = default_model
        return GeminiClient(**init_kwargs)

    elif provider in ("qwen3-coder-flash", "dashscope", "qwen"):
        from verilog_gen.agent.dashscope_client import DashScopeClient
        init_kwargs = dict(
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        if api_key is not None:
            init_kwargs["api_key"] = api_key
        if default_model is not None:
            init_kwargs["default_model"] = default_model
        return DashScopeClient(**init_kwargs)

    else:
        raise ValueError(
            f"Unknown cloud provider: '{provider}'. "
            "Choose 'gemini' or 'qwen3-coder-flash'."
        )
