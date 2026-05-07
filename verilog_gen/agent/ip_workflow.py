"""
IPWorkflow — end-to-end workflow for generic RTL IP blocks.

Pipeline:
  1. fetch_reference  — load (or download) the open-source reference RTL
  2. generate_rtl     — LLM generates a Verilog-2001 DUT from the user spec,
                        using the reference as structural context
  3. [TBWorkflow]     — generate testbench → compile → simulate with BFMs

The BFM files are compiled alongside the DUT and testbench by passing them
as ``aux_files`` to ``VerilogSimulator.execute()``.

Usage::

    from verilog_gen.ip.protocols.i2c_spec import I2CSpec
    from verilog_gen.agent.ip_workflow import IPWorkflow

    spec = I2CSpec(ip_name="i2c")
    wf = IPWorkflow(llm_client, spec)
    result = wf.run("I2C master, 400 kHz, 7-bit addressing, clock stretching")
    print(result.passed, result.dut_code[:200])
"""

from __future__ import annotations

import logging
import re
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from verilog_gen.agent.tb_workflow import TBWorkflow, TBWorkflowResult
from verilog_gen.ip.catalog import IPSpec
from verilog_gen.ip.fetcher import fetch_reference
from verilog_gen.ip.ip_prompts import (
    I2C_RTL_PROMPT, UART_RTL_PROMPT, SPI_RTL_PROMPT,
    I3C_RTL_PROMPT, SMBUS_RTL_PROMPT, RTL_REPAIR_PROMPT,
)
from verilog_gen.ip.rtl_knowledge_base import RTLComplianceDB
from verilog_gen.ip.rtl_validator import validate_verilog2001, violations_to_feedback
from verilog_gen.tb_framework.tb_builder import TBBuilder
from verilog_gen.tools.verilog_tools import VerilogSimulator

logger = logging.getLogger(__name__)

# Map ip_name → RTL prompt template string
_RTL_PROMPTS: Dict[str, str] = {
    "i2c": I2C_RTL_PROMPT,
    "uart": UART_RTL_PROMPT,
    "spi": SPI_RTL_PROMPT,
    "i3c": I3C_RTL_PROMPT,
    "smbus": SMBUS_RTL_PROMPT,
}

# Shared RTL compliance DB — initialised once per process
_rtl_kb: Optional[RTLComplianceDB] = None


def _get_rtl_kb() -> RTLComplianceDB:
    """Return the process-level RTLComplianceDB, creating it on first call."""
    global _rtl_kb
    if _rtl_kb is None:
        _rtl_kb = RTLComplianceDB()
    return _rtl_kb


@dataclass
class IPWorkflowResult:
    """
    Result from an :class:`IPWorkflow` run.

    Extends :class:`TBWorkflowResult` with the generated DUT source and
    BFM auxiliary file dict.
    """

    passed: bool = False
    dut_code: str = ""
    tb_code: str = ""
    interface_summary: str = ""
    compile_success: bool = False
    sim_success: bool = False
    assertion_failures: list = field(default_factory=list)
    sim_output: str = ""
    compile_errors: str = ""
    syntax_repair_visits: int = 0
    compile_repair_visits: int = 0
    sim_repair_visits: int = 0
    rtl_generation_error: str = ""

    @classmethod
    def from_tb_result(
        cls,
        tb_result: TBWorkflowResult,
        dut_code: str = "",
        rtl_generation_error: str = "",
    ) -> "IPWorkflowResult":
        return cls(
            passed=tb_result.passed,
            dut_code=dut_code,
            tb_code=tb_result.tb_code,
            interface_summary=tb_result.interface_summary,
            compile_success=tb_result.compile_success,
            sim_success=tb_result.sim_success,
            assertion_failures=tb_result.assertion_failures,
            sim_output=tb_result.sim_output,
            compile_errors=tb_result.compile_errors,
            syntax_repair_visits=tb_result.syntax_repair_visits,
            compile_repair_visits=tb_result.compile_repair_visits,
            sim_repair_visits=tb_result.sim_repair_visits,
            rtl_generation_error=rtl_generation_error,
        )

    @classmethod
    def from_error(cls, error: str) -> "IPWorkflowResult":
        """Create a failed result when RTL generation itself errored."""
        return cls(passed=False, rtl_generation_error=error)


class IPWorkflow:
    """
    End-to-end IP RTL generation + testbench + simulation workflow.

    Args:
        llm_client: Any LLM client with a ``.generate(prompt, system, max_tokens)``
                    method (e.g. :class:`DashScopeClient`, :class:`GeminiClient`).
        spec:       An :class:`~verilog_gen.ip.catalog.IPSpec` subclass describing
                    the IP type, its BFM files, reference URL, and TB API.
    """

    #: Token budget for the RTL generation step.
    RTL_MAX_TOKENS = 8192

    #: Maximum characters of reference RTL to inject (structural cues only).
    #: Reduced from 8 000 to 2 000 because the RAG context now carries the
    #: compliance examples, making the full reference redundant.
    RTL_REFERENCE_MAX_CHARS = 2000

    #: How many pre-compile validator repair attempts to make before giving up.
    RTL_VALIDATE_REPAIRS = 2

    def __init__(self, llm_client: Any, spec: IPSpec) -> None:
        self.llm_client = llm_client
        self.spec = spec
        self._tb_workflow = TBWorkflow(llm_client)
        self._tb_builder = TBBuilder(spec)
        self._rtl_kb = _get_rtl_kb()

    # ── Public API ───────────────────────────────────────────────────────────

    def run(self, user_spec: str) -> IPWorkflowResult:
        """
        Run the full IP generation + testbench + simulation pipeline.

        Args:
            user_spec: Natural-language description of the desired IP behaviour
                       (e.g. "I2C master, 400 kHz, 7-bit addressing").

        Returns:
            :class:`IPWorkflowResult` with pass/fail and all diagnostic fields.
        """
        # ── Step 1: Load reference RTL ─────────────────────────────────────
        reference_rtl = self._load_reference()

        # ── Step 2: Generate DUT RTL ────────────────────────────────────────
        dut_code, rtl_error = self._generate_rtl(user_spec, reference_rtl)
        if rtl_error:
            return IPWorkflowResult.from_error(rtl_error)

        # ── Step 3: Build BFM prompt addendum + aux_files ───────────────────
        try:
            prompt_addendum, aux_files = self._tb_builder.build(dut_code)
        except FileNotFoundError as exc:
            return IPWorkflowResult.from_error(f"BFM file missing: {exc}")

        # ── Step 4: Build TB specification with BFM context ─────────────────
        tb_spec = self._build_tb_specification(user_spec, prompt_addendum)

        # ── Step 5: Run TBWorkflow (generate TB → compile → simulate) ───────
        #
        # TBWorkflow uses VerilogSimulator internally with no aux_files.
        # For BFM compilation we override the simulate node to pass aux_files.
        # The cleanest approach: patch the simulator inside TBWorkflow's graph
        # by subclassing or by running a custom simulate step here.
        #
        # Current approach: run TBWorkflow normally for generate/syntax/compile,
        # then re-run the final simulation manually with aux_files.
        tb_result = self._run_tb_with_bfm(dut_code, tb_spec, aux_files)

        return IPWorkflowResult.from_tb_result(tb_result, dut_code=dut_code)

    # ── Private helpers ──────────────────────────────────────────────────────

    def _load_reference(self) -> str:
        """Return cached reference RTL, fetching from URL if needed."""
        if self.spec.reference_cached:
            return self.spec.load_reference()
        if self.spec.reference_url:
            try:
                return fetch_reference(
                    self.spec.ip_name,
                    self.spec.reference_url,
                )
            except Exception as exc:
                logger.warning(
                    "IPWorkflow: could not fetch reference RTL for %s: %s",
                    self.spec.ip_name,
                    exc,
                )
        return ""

    def _generate_rtl(
        self, user_spec: str, reference_rtl: str
    ) -> tuple[str, str]:
        """
        Ask the LLM to generate the DUT RTL, then run a pre-compile
        Verilog-2001 compliance check and repair loop.

        Strategy:
        1. Retrieve targeted RAG context from :class:`RTLComplianceDB`.
        2. Build the generation prompt with RAG context + truncated reference
           (2 000 chars vs previous 8 000 — ≥60 % token saving).
        3. Call the LLM.
        4. Run :func:`validate_verilog2001` on the output.
        5. If violations found, call the LLM again with a repair prompt
           (up to :attr:`RTL_VALIDATE_REPAIRS` attempts).

        Returns:
            ``(dut_code, error_message)`` — error_message is empty on success.
        """
        rtl_prompt_template = _RTL_PROMPTS.get(self.spec.ip_name)
        if rtl_prompt_template is None:
            return "", f"No RTL prompt registered for ip_name='{self.spec.ip_name}'"

        # ── RAG context (token-optimised compliance examples) ────────────────
        rag_context = self._rtl_kb.get_rag_context(
            self.spec.ip_name, max_chars=3000
        )

        # ── Reference RTL (structural cues only — truncated) ─────────────────
        ref_excerpt = (
            reference_rtl[: self.RTL_REFERENCE_MAX_CHARS]
            if reference_rtl
            else "(no reference available)"
        )

        system_prompt = rtl_prompt_template.format(
            rag_context=rag_context,
            reference_rtl=ref_excerpt,
            user_spec=user_spec,
        )

        try:
            raw = self.llm_client.generate(
                prompt=(
                    f"Generate the Verilog-2001 {self.spec.ip_name.upper()} "
                    "master controller as specified."
                ),
                system=system_prompt,
                max_tokens=self.RTL_MAX_TOKENS,
            )
        except Exception as exc:
            return "", f"LLM RTL generation failed: {exc}"

        dut_code = _extract_module(raw)
        if not dut_code:
            return "", f"LLM did not return a valid Verilog module:\n{raw[:500]}"

        logger.info(
            "IPWorkflow: generated %d chars of RTL for %s",
            len(dut_code),
            self.spec.ip_name,
        )

        # ── Pre-compile Verilog-2001 compliance check + repair loop ──────────
        dut_code = self._validate_and_repair_rtl(dut_code)

        return dut_code, ""

    def _validate_and_repair_rtl(self, dut_code: str) -> str:
        """
        Run the static Verilog-2001 validator; if violations are found, ask
        the LLM to repair the code (up to :attr:`RTL_VALIDATE_REPAIRS` tries).

        Returns the best available DUT code (repaired or original).
        """
        for attempt in range(self.RTL_VALIDATE_REPAIRS + 1):
            violations = validate_verilog2001(dut_code)
            if not violations:
                if attempt > 0:
                    logger.info(
                        "IPWorkflow: RTL passed validator after %d repair(s)",
                        attempt,
                    )
                return dut_code

            if attempt == self.RTL_VALIDATE_REPAIRS:
                logger.warning(
                    "IPWorkflow: %d violation(s) remain after %d repair attempt(s) — "
                    "proceeding to compiler (it will catch remaining issues)",
                    len(violations),
                    attempt,
                )
                return dut_code

            feedback = violations_to_feedback(violations)
            logger.info(
                "IPWorkflow: %d violation(s) detected — repair attempt %d/%d",
                len(violations),
                attempt + 1,
                self.RTL_VALIDATE_REPAIRS,
            )
            try:
                raw = self.llm_client.generate(
                    prompt="Fix the Verilog-2001 violations and return the corrected module.",
                    system=RTL_REPAIR_PROMPT.format(
                        violations=feedback,
                        dut_code=dut_code,
                    ),
                    max_tokens=self.RTL_MAX_TOKENS,
                )
            except Exception as exc:
                logger.warning("IPWorkflow: RTL repair LLM call failed: %s", exc)
                return dut_code

            repaired = _extract_module(raw)
            if repaired:
                dut_code = repaired
            else:
                logger.warning(
                    "IPWorkflow: repair attempt %d returned no valid module — keeping previous",
                    attempt + 1,
                )
                return dut_code

        return dut_code

    def _build_tb_specification(self, user_spec: str, prompt_addendum: str) -> str:
        """Combine user spec with BFM API context for the TB writer."""
        tb_spec_parts = [user_spec]
        tb_spec_dict = self.spec.to_tb_spec()
        if tb_spec_dict.get("bfm_api"):
            tb_spec_parts.append(prompt_addendum)
        return "\n\n".join(tb_spec_parts)

    def _run_tb_with_bfm(
        self,
        dut_code: str,
        tb_spec: str,
        aux_files: Dict[str, str],
    ) -> TBWorkflowResult:
        """
        Run TBWorkflow then re-simulate with BFM aux_files if needed.

        TBWorkflow's internal simulate node does not know about aux_files.
        Strategy:
        1. Run TBWorkflow normally — it generates + syntax-checks + compile-checks the TB.
        2. After TBWorkflow, take the final tb_code and re-run simulation with aux_files.
        3. Return a merged TBWorkflowResult with the BFM-aware simulation result.
        """
        # Run TBWorkflow up to (and including) simulation.
        tb_result = self._tb_workflow.run(dut_code=dut_code, specification=tb_spec)

        if not tb_result.tb_code:
            # TBWorkflow failed to generate any TB
            return tb_result

        # Re-run simulation with BFM aux_files for the final TB code.
        bfm_result = self._simulate_with_bfm(dut_code, tb_result.tb_code, aux_files)

        # Merge: use TB code from TBWorkflow, sim result from BFM-aware run.
        from dataclasses import replace as dc_replace
        merged = dc_replace(
            tb_result,
            passed=bfm_result["sim_passed"],
            compile_success=bfm_result["compile_success"],
            sim_success=bfm_result["sim_success"],
            assertion_failures=bfm_result["assertion_failures"],
            sim_output=bfm_result["sim_output"],
            compile_errors=bfm_result["compile_errors"],
        )
        return merged

    def _simulate_with_bfm(
        self,
        dut_code: str,
        tb_code: str,
        aux_files: Dict[str, str],
    ) -> Dict[str, Any]:
        """Run VerilogSimulator with BFM aux_files; return metadata dict."""
        sim = VerilogSimulator(work_dir=tempfile.mkdtemp(prefix="ipwf_sim_"))
        obs = sim.execute(
            dut_code=dut_code,
            testbench_code=tb_code,
            aux_files=aux_files,
        )
        meta = obs.metadata or {}
        assertion_failures = meta.get("assertion_failures", [])
        sim_passed = (
            meta.get("compile_success", False)
            and meta.get("sim_success", False)
            and not assertion_failures
        )
        return {
            "sim_passed": sim_passed,
            "compile_success": meta.get("compile_success", False),
            "sim_success": meta.get("sim_success", False),
            "assertion_failures": assertion_failures,
            "sim_output": meta.get("sim_output", ""),
            "compile_errors": meta.get("compile_errors", ""),
        }


# ── Helpers ───────────────────────────────────────────────────────────────────

def _extract_module(raw: str) -> str:
    """Extract module...endmodule block from raw LLM output."""
    # Remove thinking blocks
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL)
    text = re.sub(r"<thinking>.*?</thinking>", "", text, flags=re.DOTALL)
    # Strip markdown fences
    text = re.sub(r"```(?:verilog|Verilog|hdl|systemverilog)?\s*\n?", "", text)
    text = re.sub(r"```\s*", "", text)
    match = re.search(r"(module\s+\w+.*?endmodule)", text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return text.strip()
