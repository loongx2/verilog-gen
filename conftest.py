import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="Include live Ollama LLM round-trip tests.",
    )


@pytest.fixture
def run_live(request):
    return request.config.getoption("--run-live", default=False)


def pytest_configure(config):
    # Suppress warning from pytest trying to collect agent classes named Test*
    config.addinivalue_line(
        "filterwarnings",
        "ignore::pytest.PytestCollectionWarning",
    )
