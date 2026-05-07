import os

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="Include live cloud LLM round-trip tests (qwen3-coder-flash or Gemini).",
    )


@pytest.fixture
def run_live(request):
    return request.config.getoption("--run-live", default=False)


@pytest.fixture
def live_backend():
    """Return the available cloud backend name, or None if neither key is set."""
    if os.environ.get("QWEN_API_KEY"):
        return "qwen"
    if os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    return None


def make_live_client():
    """Create a live LLM client for use in --run-live tests.

    Priority:
      1. qwen3-coder-flash via QWEN_API_KEY (DashScopeClient)
      2. Gemini via GOOGLE_API_KEY (GeminiClient)
      3. pytest.skip if neither key is available
    """
    api_key = os.environ.get("QWEN_API_KEY", "")
    if api_key:
        from verilog_gen.agent.dashscope_client import DashScopeClient
        return DashScopeClient(api_key=api_key)
    if os.environ.get("GOOGLE_API_KEY"):
        from verilog_gen.agent.gemini_client import GeminiClient
        return GeminiClient()
    pytest.skip("Neither QWEN_API_KEY nor GOOGLE_API_KEY is set")


def pytest_configure(config):
    # Suppress warning from pytest trying to collect agent classes named Test*
    config.addinivalue_line(
        "filterwarnings",
        "ignore::pytest.PytestCollectionWarning",
    )
