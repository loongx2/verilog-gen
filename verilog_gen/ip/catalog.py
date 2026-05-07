"""
IP Catalog — base dataclass and registry for supported RTL IP types.

Each entry in ``ip_registry`` maps an IP name to its ``IPSpec`` instance.
Protocol-specific subclasses live in ``verilog_gen/ip/protocols/``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional


# Directory where fetched reference RTL files are cached.
_REF_DIR = os.path.join(os.path.dirname(__file__), "references")


@dataclass
class IPSpec:
    """
    Base descriptor for a supported RTL IP type.

    Attributes:
        ip_name:       Short identifier, e.g. ``"i2c"``, ``"uart"``.
        bfm_files:     List of BFM filenames (relative to
                       ``verilog_gen/tb_framework/bfm/``) to compile alongside
                       the DUT and testbench.
        reference_url: GitHub raw URL of the canonical open-source reference
                       RTL.  Used by :func:`verilog_gen.ip.fetcher.fetch_reference`
                       to seed the LLM context.
        tb_bfm_api:    Human-readable summary of the BFM task API injected into
                       the TB writer prompt so the LLM knows what tasks are
                       available.
    """

    ip_name: str
    bfm_files: List[str] = field(default_factory=list)
    reference_url: str = ""
    tb_bfm_api: str = ""

    # ── Derived paths ────────────────────────────────────────────────────────

    @property
    def reference_cache_path(self) -> str:
        """Absolute path where the reference RTL is (or will be) cached."""
        return os.path.join(_REF_DIR, f"{self.ip_name}_reference.v")

    @property
    def reference_cached(self) -> bool:
        """True when the reference RTL file already exists on disk."""
        return os.path.isfile(self.reference_cache_path)

    def load_reference(self) -> str:
        """Return the cached reference RTL text, or an empty string."""
        if self.reference_cached:
            with open(self.reference_cache_path) as fh:
                return fh.read()
        return ""

    # ── TB context ───────────────────────────────────────────────────────────

    def to_tb_spec(self) -> Dict[str, str]:
        """
        Return a dict of extra context keys injected into ``TB_WRITER_PROMPT``
        for this IP type.  Subclasses override to add protocol parameters.
        """
        return {
            "ip_name": self.ip_name,
            "bfm_api": self.tb_bfm_api,
        }


# ── Registry ─────────────────────────────────────────────────────────────────

# Populated by each protocol module on import.
ip_registry: Dict[str, IPSpec] = {}
