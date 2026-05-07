"""
TBBuilder — assembles auxiliary BFM files and TB prompt addendum for an IP type.

Usage::

    from verilog_gen.ip.protocols.i2c_spec import I2CSpec
    from verilog_gen.tb_framework.tb_builder import TBBuilder

    spec = I2CSpec(ip_name="i2c")
    builder = TBBuilder(spec)
    prompt_addendum, aux_files = builder.build(dut_code)

``prompt_addendum`` is appended to ``TB_WRITER_PROMPT`` so the LLM knows which
BFM tasks are available.

``aux_files`` is ``{filename: content}`` passed to
``VerilogSimulator.execute(aux_files=...)`` so iverilog compiles the BFMs
alongside the DUT and testbench.
"""

from __future__ import annotations

import os
from typing import Dict, Tuple

from verilog_gen.ip.catalog import IPSpec

# Directory containing hand-written BFM Verilog files.
_BFM_DIR = os.path.join(os.path.dirname(__file__), "bfm")


class TBBuilder:
    """
    Assembles BFM context for a specific IP type.

    Args:
        spec: An :class:`~verilog_gen.ip.catalog.IPSpec` (or subclass) instance
              describing the IP type.
    """

    def __init__(self, spec: IPSpec) -> None:
        self.spec = spec

    def build(self, dut_code: str = "") -> Tuple[str, Dict[str, str]]:
        """
        Build the TB prompt addendum and the auxiliary file dict.

        Args:
            dut_code: The generated DUT source (used for future port-matching
                      enhancements; not required for basic BFM injection).

        Returns:
            A ``(prompt_addendum, aux_files)`` tuple where:

            ``prompt_addendum`` (str)
                Extra section appended to ``TB_WRITER_PROMPT`` listing the
                available BFM module name, tasks, and wiring requirements.

            ``aux_files`` (dict[str, str])
                ``{filename: verilog_content}`` dict passed directly to
                ``VerilogSimulator.execute(aux_files=...)``.
        """
        aux_files: Dict[str, str] = {}
        missing: list[str] = []

        for bfm_fname in self.spec.bfm_files:
            bfm_path = os.path.join(_BFM_DIR, bfm_fname)
            if os.path.isfile(bfm_path):
                with open(bfm_path) as fh:
                    aux_files[bfm_fname] = fh.read()
            else:
                missing.append(bfm_fname)

        if missing:
            raise FileNotFoundError(
                f"TBBuilder: BFM file(s) not found in {_BFM_DIR}: {missing}"
            )

        prompt_addendum = self._build_prompt_addendum(aux_files)
        return prompt_addendum, aux_files

    # ── Private ──────────────────────────────────────────────────────────────

    def _build_prompt_addendum(self, aux_files: Dict[str, str]) -> str:
        """Construct the BFM section appended to the TB writer prompt."""
        lines = [
            "",
            "=" * 70,
            f"BFM CONTEXT FOR {self.spec.ip_name.upper()} TESTBENCH",
            "=" * 70,
            "",
            f"The following BFM module(s) are compiled alongside the DUT:",
            "",
        ]
        for fname in aux_files:
            lines.append(f"  {fname}")
        lines += [
            "",
            "BFM TASK API:",
            self.spec.tb_bfm_api,
            "",
            "INSTANTIATION:",
            f"  Instantiate the BFM module in your testbench alongside the DUT.",
            f"  Connect the shared bus wires to both the DUT and the BFM.",
            "=" * 70,
        ]
        return "\n".join(lines)
