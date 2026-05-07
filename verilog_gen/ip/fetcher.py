"""
Reference RTL fetcher.

Downloads and caches open-source Verilog reference files from GitHub (or any
URL) so the LLM has a concrete structural context when generating new RTL.

The file is stored once in ``verilog_gen/ip/references/`` and reused on
subsequent calls without hitting the network.
"""

from __future__ import annotations

import logging
import os
import urllib.request
from typing import Optional

logger = logging.getLogger(__name__)

_REF_DIR = os.path.join(os.path.dirname(__file__), "references")


def fetch_reference(
    name: str,
    url: str,
    cache_dir: Optional[str] = None,
    force: bool = False,
) -> str:
    """
    Fetch and cache a reference Verilog file.

    If the cached file already exists and ``force`` is False, the cached
    content is returned immediately (no network call).

    Args:
        name:      IP name used to derive the cache filename,
                   e.g. ``"i2c"`` → ``<cache_dir>/i2c_reference.v``.
        url:       Raw URL to fetch from (e.g. GitHub raw URL).
        cache_dir: Directory where the file is cached.
                   Defaults to ``verilog_gen/ip/references/``.
        force:     If True, re-download even when the cached file exists.

    Returns:
        The Verilog source text.

    Raises:
        urllib.error.URLError: When the download fails and no cached file
        exists.
    """
    cache_dir = cache_dir or _REF_DIR
    os.makedirs(cache_dir, exist_ok=True)
    cache_path = os.path.join(cache_dir, f"{name}_reference.v")

    if os.path.isfile(cache_path) and not force:
        logger.debug("fetch_reference: cache hit for %s at %s", name, cache_path)
        with open(cache_path) as fh:
            return fh.read()

    logger.info("fetch_reference: downloading %s from %s", name, url)
    with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310
        content = resp.read().decode("utf-8", errors="replace")

    with open(cache_path, "w") as fh:
        fh.write(content)
    logger.info("fetch_reference: cached %s (%d bytes)", cache_path, len(content))
    return content
