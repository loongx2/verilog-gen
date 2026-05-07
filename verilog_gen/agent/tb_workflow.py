"""
TBWorkflow — focused sub-agent workflow for testbench generation and simulation.

Design principles:
- Minimise context per LLM node: agents see interface_summary (~20 lines), NOT full DUT source
- Parallel syntax repair: 2 concurrent LLM calls, first passing result wins
- Bounded retry loops: syntax ≤3, compile ≤3, sim ≤2
- Tool nodes (compile_check, simulate) receive full dut_code as needed

Graph topology:
    parse_dut → generate_tb → syntax_check ⇄ syntax_repair (×3 max)
                                ↓ ok
                             compile_check ⇄ compile_repair (×3 max)
                                ↓ ok
                              simulate ⇄ sim_repair (×2 max)
                                ↓ pass
                              [done]
"""

from __future__ import annotations

import logging
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from verilog_gen.agent.call_graph import AgentNode, CallGraph, ConditionalEdge, GraphContext
from verilog_gen.prompts.focused_prompts import (
    TB_COMPILE_FIXER_PROMPT,
    TB_SIM_FIXER_PROMPT,
    TB_SYNTAX_FIXER_PROMPT,
    TB_WRITER_PROMPT,
)
from verilog_gen.tools.module_parser import parse_module
from verilog_gen.tools.verilog_checker_py import VerilogSyntaxCheckerPy
from verilog_gen.tools.verilog_tools import VerilogSimulator, VerilogSyntaxChecker

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────────────────────────────────────
# Token budgets per node
# ──────────────────────────────────────────────────────────────────────────────
_TB_WRITER_MAX_TOKENS = 4096
_TB_SYNTAX_MAX_TOKENS = 2048
_TB_COMPILE_MAX_TOKENS = 4096
_TB_SIM_MAX_TOKENS = 4096

# Retry limits
_SYNTAX_MAX_VISITS = 3
_COMPILE_MAX_VISITS = 3
_SIM_MAX_VISITS = 2

# Number of parallel candidates for syntax repair
_SYNTAX_PARALLEL_CANDIDATES = 2


# ──────────────────────────────────────────────────────────────────────────────
# Code extraction helper
# ──────────────────────────────────────────────────────────────────────────────

def _extract_tb(raw: str) -> str:
    """Strip markdown fences and thinking blocks; return module...endmodule."""
    text = raw
    # Remove thinking tags
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"<thinking>.*?</thinking>", "", text, flags=re.DOTALL)
    # Strip markdown fences
    text = re.sub(r"```(?:verilog|Verilog|hdl|systemverilog)?\s*\n?", "", text)
    text = re.sub(r"```\s*", "", text)
    # Extract module...endmodule block
    match = re.search(r"(module\s+\w+.*?endmodule)", text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return text.strip()


# ──────────────────────────────────────────────────────────────────────────────
# Node functions
# ──────────────────────────────────────────────────────────────────────────────

def _node_parse_dut(dut_code: str) -> Dict[str, Any]:
    """Pure: parse DUT and produce a compact interface summary."""
    try:
        iface = parse_module(dut_code)
        summary = iface.format_for_prompt()
    except Exception as exc:
        logger.warning("TBWorkflow: parse_module failed (%s); using empty summary", exc)
        summary = ""
    return {"interface_summary": summary}


def _node_generate_tb(llm_client: Any, interface_summary: str, specification: str) -> Dict[str, Any]:
    """Online: generate testbench from interface summary + spec only."""
    prompt = (
        f"MODULE INTERFACE:\n{interface_summary}\n\n"
        f"SPECIFICATION:\n{specification or '(none provided)'}"
    )
    raw = llm_client.generate(
        prompt=prompt,
        system=TB_WRITER_PROMPT,
        max_tokens=_TB_WRITER_MAX_TOKENS,
    )
    tb_code = _extract_tb(raw)
    return {"tb_code": tb_code}


def _node_syntax_check(tb_code: str) -> Dict[str, Any]:
    """Tool: check testbench-only syntax using the pure-Python checker.

    The pure-Python checker is used (not iverilog) because the TB is checked
    *before* the DUT is available for linking.  iverilog would fail with
    "Unknown module" errors even for syntactically correct testbenches.
    """
    checker = VerilogSyntaxCheckerPy()
    obs = checker.execute(tb_code)
    return {
        "syntax_ok": obs.success,
        "syntax_errors": "" if obs.success else obs.content,
    }


def _node_syntax_repair(llm_client: Any, tb_code: str, syntax_errors: str) -> Dict[str, Any]:
    """Online (parallel): fix syntax errors; 2 candidates, first passing wins."""

    def _attempt(_: int) -> str:
        prompt = (
            f"TESTBENCH WITH SYNTAX ERRORS:\n```verilog\n{tb_code}\n```\n\n"
            f"ERRORS:\n{syntax_errors}"
        )
        raw = llm_client.generate(
            prompt=prompt,
            system=TB_SYNTAX_FIXER_PROMPT,
            max_tokens=_TB_SYNTAX_MAX_TOKENS,
        )
        return _extract_tb(raw)

    checker = VerilogSyntaxCheckerPy()

    # Always run all N candidates to completion (no early cancellation) so the
    # thread count is deterministic — useful for testing and avoids races.
    def _run_candidate(idx: int) -> tuple[str, bool]:
        try:
            candidate = _attempt(idx)
            obs = checker.execute(candidate)
            return candidate, obs.success
        except Exception as exc:
            logger.warning("TBWorkflow syntax_repair candidate %d failed: %s", idx, exc)
            return tb_code, False

    with ThreadPoolExecutor(max_workers=_SYNTAX_PARALLEL_CANDIDATES) as ex:
        results = list(ex.map(_run_candidate, range(_SYNTAX_PARALLEL_CANDIDATES)))

    # Pick first passing candidate; fall back to first candidate overall
    for candidate, ok in results:
        if ok:
            return {"tb_code": candidate}
    return {"tb_code": results[0][0] if results else tb_code}


def _node_compile_check(dut_code: str, tb_code: str) -> Dict[str, Any]:
    """Tool: compile DUT + TB together to find link/port errors."""
    sim = VerilogSimulator(work_dir=tempfile.mkdtemp(prefix="tbwf_compile_"))
    obs = sim.execute(dut_code=dut_code, testbench_code=tb_code)
    meta = obs.metadata or {}
    compile_ok = meta.get("compile_success", False)
    compile_errors = meta.get("compile_errors", "") if not compile_ok else ""
    return {
        "compile_ok": compile_ok,
        "compile_errors": compile_errors,
    }


def _node_compile_repair(
    llm_client: Any, interface_summary: str, tb_code: str, compile_errors: str
) -> Dict[str, Any]:
    """Online: fix compile errors using interface_summary for port reference."""
    system = TB_COMPILE_FIXER_PROMPT.format(interface_summary=interface_summary)
    prompt = (
        f"TESTBENCH WITH COMPILE ERRORS:\n```verilog\n{tb_code}\n```\n\n"
        f"COMPILE ERRORS:\n{compile_errors}"
    )
    raw = llm_client.generate(
        prompt=prompt,
        system=system,
        max_tokens=_TB_COMPILE_MAX_TOKENS,
    )
    return {"tb_code": _extract_tb(raw)}


def _node_simulate(dut_code: str, tb_code: str) -> Dict[str, Any]:
    """Tool: run full simulation, capture assertion failures."""
    sim = VerilogSimulator(work_dir=tempfile.mkdtemp(prefix="tbwf_sim_"))
    obs = sim.execute(dut_code=dut_code, testbench_code=tb_code)
    meta = obs.metadata or {}
    assertion_failures = meta.get("assertion_failures", [])
    sim_output = meta.get("sim_output", obs.content or "")
    sim_passed = (
        meta.get("compile_success", False)
        and meta.get("sim_success", False)
        and not assertion_failures
    )
    return {
        "sim_passed": sim_passed,
        "assertion_failures": assertion_failures,
        "sim_output": sim_output,
        "compile_success": meta.get("compile_success", False),
        "sim_success": meta.get("sim_success", False),
        "compile_errors": meta.get("compile_errors", ""),
    }


def _node_sim_repair(
    llm_client: Any, interface_summary: str, tb_code: str, assertion_failures: list
) -> Dict[str, Any]:
    """Online: fix simulation assertion failures; DUT is assumed correct."""
    failures_text = "\n".join(assertion_failures) if assertion_failures else "(see sim_output)"
    system = TB_SIM_FIXER_PROMPT.format(interface_summary=interface_summary)
    prompt = (
        f"TESTBENCH WITH ASSERTION FAILURES:\n```verilog\n{tb_code}\n```\n\n"
        f"ASSERTION FAILURES:\n{failures_text}"
    )
    raw = llm_client.generate(
        prompt=prompt,
        system=system,
        max_tokens=_TB_SIM_MAX_TOKENS,
    )
    return {"tb_code": _extract_tb(raw)}


# ──────────────────────────────────────────────────────────────────────────────
# Graph builder
# ──────────────────────────────────────────────────────────────────────────────

def build_tb_graph(llm_client: Any) -> CallGraph:
    """Build and return the TBWorkflow CallGraph for the given LLM client."""

    graph = CallGraph()

    # ── Node definitions ──────────────────────────────────────────────────────

    graph.add_node(AgentNode(
        name="parse_dut",
        role="DUT interface parser",
        input_keys=["dut_code"],
        output_keys=["interface_summary"],
        agent_or_fn=_node_parse_dut,
        model_type="pure",
    ))

    def _generate_tb_bound(**kw):
        return _node_generate_tb(llm_client, **kw)

    graph.add_node(AgentNode(
        name="generate_tb",
        role="Testbench writer",
        input_keys=["interface_summary", "specification"],
        output_keys=["tb_code"],
        agent_or_fn=_generate_tb_bound,
        model_type="online",
    ))

    graph.add_node(AgentNode(
        name="syntax_check",
        role="Testbench syntax checker",
        input_keys=["tb_code"],
        output_keys=["syntax_ok", "syntax_errors"],
        agent_or_fn=_node_syntax_check,
        model_type="tool",
    ))

    def _syntax_repair_bound(**kw):
        return _node_syntax_repair(llm_client, **kw)

    graph.add_node(AgentNode(
        name="syntax_repair",
        role="Testbench syntax fixer (parallel)",
        input_keys=["tb_code", "syntax_errors"],
        output_keys=["tb_code"],
        agent_or_fn=_syntax_repair_bound,
        model_type="online",
    ))

    graph.add_node(AgentNode(
        name="compile_check",
        role="DUT+TB compile check",
        input_keys=["dut_code", "tb_code"],
        output_keys=["compile_ok", "compile_errors"],
        agent_or_fn=_node_compile_check,
        model_type="tool",
    ))

    def _compile_repair_bound(**kw):
        return _node_compile_repair(llm_client, **kw)

    graph.add_node(AgentNode(
        name="compile_repair",
        role="Testbench compile error fixer",
        input_keys=["interface_summary", "tb_code", "compile_errors"],
        output_keys=["tb_code"],
        agent_or_fn=_compile_repair_bound,
        model_type="online",
    ))

    graph.add_node(AgentNode(
        name="simulate",
        role="DUT+TB simulator",
        input_keys=["dut_code", "tb_code"],
        output_keys=["sim_passed", "assertion_failures", "sim_output",
                     "compile_success", "sim_success", "compile_errors"],
        agent_or_fn=_node_simulate,
        model_type="tool",
    ))

    def _sim_repair_bound(**kw):
        return _node_sim_repair(llm_client, **kw)

    graph.add_node(AgentNode(
        name="sim_repair",
        role="Testbench simulation fixer",
        input_keys=["interface_summary", "tb_code", "assertion_failures"],
        output_keys=["tb_code"],
        agent_or_fn=_sim_repair_bound,
        model_type="online",
    ))

    # ── Edge definitions ──────────────────────────────────────────────────────

    # parse_dut → generate_tb (unconditional)
    graph.add_edge("parse_dut", "generate_tb", label="always")

    # generate_tb → syntax_check (unconditional)
    graph.add_edge("generate_tb", "syntax_check", label="always")

    # syntax_check → syntax_repair (syntax failed, retry budget remaining)
    graph.add_edge(
        "syntax_check",
        "syntax_repair",
        condition=lambda ctx: (
            not ctx.get("syntax_ok", True)
            and ctx.visits("syntax_repair") < _SYNTAX_MAX_VISITS
        ),
        label="syntax_fail",
    )

    # syntax_check → compile_check (syntax ok OR budget exhausted)
    graph.add_edge(
        "syntax_check",
        "compile_check",
        condition=lambda ctx: (
            ctx.get("syntax_ok", False)
            or ctx.visits("syntax_repair") >= _SYNTAX_MAX_VISITS
        ),
        label="syntax_ok_or_exhausted",
    )

    # syntax_repair → syntax_check (always re-check after repair)
    graph.add_edge("syntax_repair", "syntax_check", label="always")

    # compile_check → compile_repair (compile failed, retry budget remaining)
    graph.add_edge(
        "compile_check",
        "compile_repair",
        condition=lambda ctx: (
            not ctx.get("compile_ok", True)
            and ctx.visits("compile_repair") < _COMPILE_MAX_VISITS
        ),
        label="compile_fail",
    )

    # compile_check → simulate (compile ok OR budget exhausted)
    graph.add_edge(
        "compile_check",
        "simulate",
        condition=lambda ctx: (
            ctx.get("compile_ok", False)
            or ctx.visits("compile_repair") >= _COMPILE_MAX_VISITS
        ),
        label="compile_ok_or_exhausted",
    )

    # compile_repair → compile_check (always re-check after repair)
    graph.add_edge("compile_repair", "compile_check", label="always")

    # simulate → sim_repair (sim compiled ok but assertions failed, retry budget remaining)
    graph.add_edge(
        "simulate",
        "sim_repair",
        condition=lambda ctx: (
            not ctx.get("sim_passed", True)
            and ctx.get("compile_success", False)
            and ctx.visits("sim_repair") < _SIM_MAX_VISITS
        ),
        label="sim_fail",
    )

    # simulate → compile_repair (compile failed during simulate step, retry budget remaining)
    graph.add_edge(
        "simulate",
        "compile_repair",
        condition=lambda ctx: (
            not ctx.get("compile_success", True)
            and ctx.visits("compile_repair") < _COMPILE_MAX_VISITS
        ),
        label="sim_compile_fail",
    )

    # simulate is terminal when sim_passed OR both budgets exhausted (no further edges needed —
    # CallGraph stops when no condition is satisfied)

    # sim_repair → simulate (always re-simulate after repair)
    graph.add_edge("sim_repair", "simulate", label="always")

    graph.set_entry("parse_dut")
    return graph


# ──────────────────────────────────────────────────────────────────────────────
# TBWorkflow public class
# ──────────────────────────────────────────────────────────────────────────────

class TBWorkflow:
    """
    Focused sub-agent workflow for testbench generation + simulation.

    Uses a CallGraph DAG with minimised context per LLM node:
    - LLM agents see ``interface_summary`` (~20 lines), NOT full DUT Verilog
    - Tool nodes (compile_check, simulate) receive full ``dut_code``
    - Syntax repair runs 2 parallel LLM candidates; first passing wins

    Usage::

        from verilog_gen.agent import TBWorkflow
        wf = TBWorkflow(llm_client)
        result = wf.run(dut_code, spec="4-bit up counter with enable")
        print(result.passed, result.tb_code)
    """

    def __init__(self, llm_client: Any):
        self.llm_client = llm_client
        self._graph = build_tb_graph(llm_client)

    def run(self, dut_code: str, specification: str = "") -> "TBWorkflowResult":
        """
        Run the full TB-generation → simulation workflow.

        Args:
            dut_code: Complete Verilog source of the DUT.
            specification: Natural-language description for the LLM writer.

        Returns:
            :class:`TBWorkflowResult` with pass/fail status and details.
        """
        initial: Dict[str, Any] = {
            "dut_code": dut_code,
            "specification": specification,
            # defaults so nodes don't KeyError on first visit
            "interface_summary": "",
            "tb_code": "",
            "syntax_ok": False,
            "syntax_errors": "",
            "compile_ok": False,
            "compile_errors": "",
            "sim_passed": False,
            "assertion_failures": [],
            "sim_output": "",
            "compile_success": False,
            "sim_success": False,
        }
        ctx = self._graph.execute(initial)
        return TBWorkflowResult.from_context(ctx)


@dataclass
class TBWorkflowResult:
    """Result from a :class:`TBWorkflow` run."""

    passed: bool = False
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

    @classmethod
    def from_context(cls, ctx: GraphContext) -> "TBWorkflowResult":
        visits = ctx.get("_graph_visit_counts", {})
        return cls(
            passed=ctx.get("sim_passed", False),
            tb_code=ctx.get("tb_code", ""),
            interface_summary=ctx.get("interface_summary", ""),
            compile_success=ctx.get("compile_success", False),
            sim_success=ctx.get("sim_success", False),
            assertion_failures=ctx.get("assertion_failures", []),
            sim_output=ctx.get("sim_output", ""),
            compile_errors=ctx.get("compile_errors", ""),
            syntax_repair_visits=visits.get("syntax_repair", 0),
            compile_repair_visits=visits.get("compile_repair", 0),
            sim_repair_visits=visits.get("sim_repair", 0),
        )
