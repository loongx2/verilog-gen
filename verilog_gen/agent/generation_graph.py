"""
Generation Graph — wires the Verilog generation pipeline as a CallGraph DAG.

The graph replaces the monolithic loops in VerilogMaker.generate() and
VerilogMaker.simulate() with explicit node definitions and conditional edges.

Entry point::

    graph = build_generation_graph(agents, tools, config)
    ctx   = graph.execute({"spec": "...", "output_dir": "output", "errors": []})
    # ctx["verilog_code"], ctx["tb_code"], ctx["output_file"], ctx["success"]

Node model assignments
~~~~~~~~~~~~~~~~~~~~~~
- LOCAL   (Ollama):  generate_code
- ONLINE  (cloud):   code_repair, tb_generate, tb_repair, debug_dut
- TOOL    (iverilog/vvp): syntax_check, tb_validate, simulate
- PURE    (pure-Python): retrieve_knowledge, extract_module, parse_interface, save_result
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from verilog_gen.agent.call_graph import AgentNode, CallGraph, GraphContext

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Pure helper functions (wrapped as graph nodes)
# ──────────────────────────────────────────────────────────────────────────────

def _extract_module(raw_code: Optional[str]) -> Dict[str, Any]:
    """Strip markdown fences and return the first module...endmodule block."""
    if not raw_code:
        return {"verilog_code": "", "extract_ok": False}

    text = raw_code
    # Strip thinking blocks
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"<thinking>.*?</thinking>", "", text, flags=re.DOTALL)
    # Strip markdown fences
    text = re.sub(r"```(?:verilog|Verilog|hdl|systemverilog)?\s*\n", "", text)
    text = re.sub(r"```\s*", "", text)
    # Strip JSON wrappers
    json_match = re.search(
        r'"\s*(?:code|verilog|module_code|output|fixed_code|verilog_code)"\s*:\s*"((?:[^"\\]|\\.)*)"',
        text,
    )
    if json_match:
        inner = json_match.group(1).replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
        m = re.search(r"(module\s+\w+.*?endmodule)", inner, re.DOTALL)
        if m:
            return {"verilog_code": m.group(1).strip(), "extract_ok": True}

    m = re.search(r"(module\s+\w+.*?endmodule)", text, re.DOTALL)
    if m:
        return {"verilog_code": m.group(1).strip(), "extract_ok": True}

    # Truncated — return with appended endmodule so checker reports real errors
    trunc = re.search(r"(module\s+\w+.*)", text, re.DOTALL)
    if trunc and len(trunc.group(1)) > 50:
        logger.warning("Module block appears truncated — appending endmodule")
        return {"verilog_code": trunc.group(1).strip() + "\nendmodule", "extract_ok": True}

    return {"verilog_code": raw_code or "", "extract_ok": False}


def _parse_interface(verilog_code: str) -> Dict[str, Any]:
    """Parse module interface from Verilog source."""
    from verilog_gen.tools.module_parser import parse_module
    try:
        module_info = parse_module(verilog_code)
        return {"module_info": module_info, "parse_ok": True}
    except Exception as exc:
        logger.warning("parse_module failed: %s", exc)
        return {"module_info": None, "parse_ok": False}


def _syntax_check_node(verilog_code: str) -> Dict[str, Any]:
    """iverilog syntax check — returns syntax_ok + errors string."""
    try:
        import subprocess, tempfile, os as _os
        with tempfile.NamedTemporaryFile(mode="w", suffix=".v", delete=False) as f:
            f.write(verilog_code)
            fname = f.name
        try:
            proc = subprocess.run(
                ["iverilog", "-t", "null", fname],
                capture_output=True, text=True, timeout=15,
            )
            ok = proc.returncode == 0
            errors = proc.stderr.strip() if not ok else ""
        finally:
            try:
                _os.unlink(fname)
            except OSError:
                pass
        return {"syntax_ok": ok, "errors": errors}
    except FileNotFoundError:
        # iverilog not available — pass through
        logger.warning("iverilog not found; skipping syntax check")
        return {"syntax_ok": True, "errors": ""}
    except subprocess.TimeoutExpired:
        return {"syntax_ok": False, "errors": "iverilog timed out"}


def _quick_fix_node(verilog_code: str, errors: str) -> Dict[str, Any]:
    """Apply deterministic VerilogQuickFixer rules."""
    from verilog_gen.tools.quick_fixer import VerilogQuickFixer
    fixer = VerilogQuickFixer()
    fixed, rules = fixer.fix(verilog_code, errors)
    return {"verilog_code": fixed, "quick_fix_rules": rules}


def _tb_validate_node(tb_code: str, verilog_code: str) -> Dict[str, Any]:
    """Structural + iverilog check of a testbench."""
    issues: list[str] = []

    if not re.search(r'module\s+tb\b', tb_code):
        issues.append("STRUCTURAL: testbench module must be named 'tb'")
    if '$finish' not in tb_code:
        issues.append("STRUCTURAL: missing $finish")
    if not any(kw in tb_code for kw in ('fail_count', 'FAIL', '$error', 'assert')):
        issues.append("STRUCTURAL: no assertions found")

    dut_name_m = re.search(r'module\s+(\w+)', verilog_code)
    if dut_name_m and dut_name_m.group(1) not in tb_code:
        issues.append(f"STRUCTURAL: DUT module '{dut_name_m.group(1)}' not instantiated")

    for m in re.finditer(r'while\s*\(([^)]*)\)\s*@\s*\(', tb_code):
        issues.append("STRUCTURAL: unbounded while loop — use repeat(N) instead")
        break

    for block_m in re.finditer(
        r'(?:initial|always\b[^;@(]*)\s*begin\b(.*?)(?=\bend\b)', tb_code, re.DOTALL
    ):
        body = block_m.group(1)
        if re.search(r'^\s*(reg|integer|real|time)\b', body, re.MULTILINE):
            issues.append("STRUCTURAL: variable declarations inside procedural block")
            break

    if issues:
        return {"tb_ok": False, "tb_errors": "\n".join(issues)}

    # iverilog gate
    dut_path = tb_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix="_dut.v", delete=False) as f:
            f.write(verilog_code); dut_path = f.name
        with tempfile.NamedTemporaryFile(mode="w", suffix="_tb.v", delete=False) as f:
            f.write(tb_code); tb_path = f.name
        proc = subprocess.run(
            ["iverilog", "-t", "null", dut_path, tb_path],
            capture_output=True, text=True, timeout=15,
        )
        if proc.returncode != 0:
            return {"tb_ok": False, "tb_errors": proc.stderr.strip()}
    except FileNotFoundError:
        pass
    except subprocess.TimeoutExpired:
        return {"tb_ok": False, "tb_errors": "iverilog timed out"}
    finally:
        for p in (dut_path, tb_path):
            if p:
                try:
                    os.unlink(p)
                except OSError:
                    pass

    return {"tb_ok": True, "tb_errors": ""}


def _simulate_node(verilog_code: str, tb_code: str, simulator) -> Dict[str, Any]:
    """Run compile + simulation; return sim_result dict."""
    obs = simulator.execute(dut_code=verilog_code, testbench_code=tb_code)
    meta = obs.metadata or {}
    return {
        "sim_result": {
            "passed": obs.success,
            "compile_success": meta.get("compile_success", False),
            "sim_success": meta.get("sim_success", False),
            "assertion_failures": meta.get("assertion_failures", []),
            "compile_errors": meta.get("compile_errors", ""),
            "sim_output": meta.get("sim_output", ""),
            "timed_out": meta.get("timed_out", False),
            "vcd_file": meta.get("vcd_file"),
        }
    }


def _save_result_node(verilog_code: str, tb_code: str, spec: str, output_dir: str) -> Dict[str, Any]:
    """Write the final design .v and metadata .json to output_dir."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    v_file = out / f"design_{timestamp}.v"
    if verilog_code:
        with open(v_file, "w") as f:
            f.write("// VerilogMaker Generated Code\n")
            f.write("// Specification:\n")
            for line in spec.splitlines():
                f.write(f"// {line}\n")
            f.write(f"// Timestamp: {datetime.now().isoformat()}\n\n")
            f.write(verilog_code)
    meta_file = out / f"metadata_{timestamp}.json"
    with open(meta_file, "w") as f:
        json.dump({"specification": spec, "timestamp": timestamp, "output_file": str(v_file)}, f, indent=2)
    return {"output_file": str(v_file), "success": True}


# ──────────────────────────────────────────────────────────────────────────────
# Graph builder
# ──────────────────────────────────────────────────────────────────────────────

def build_generation_graph(
    agents: Dict[str, Any],
    simulator,
    output_dir: str = "output",
) -> CallGraph:
    """
    Build and return the Verilog generation CallGraph.

    Args:
        agents: dict with keys "coder", "reflexion", "debug", "tb"
        simulator: VerilogSimulator instance
        output_dir: Directory to write output files to

    Returns:
        Configured CallGraph ready for execute()
    """
    graph = CallGraph()

    # ── Helpers to bind closure variables ──────────────────────────────────

    def make_generate_code(coder):
        def _fn(spec, retrieved_docs, errors):
            parts = []
            if retrieved_docs:
                parts.append("RELEVANT KNOWLEDGE / PATTERNS:\n" + "\n\n".join(
                    f"[{d['category']}] {d['text']}" for d in (retrieved_docs or [])[:5]
                ))
            if errors:
                parts.append(
                    "PREVIOUS ATTEMPTS FAILED — AVOID THESE MISTAKES:\n"
                    + "\n".join(f"- {e}" for e in errors[-3:])
                )
            prompt = (f"SPECIFICATION:\n{spec}\n\n" + "\n\n".join(parts)) if parts else spec
            return {"raw_code": coder.generate_code(prompt)}
        return _fn

    def make_retrieve(knowledge_base):
        def _fn(spec):
            docs = knowledge_base.search_by_category(
                query=spec,
                categories=["code_snippet", "pattern", "signal", "verification"],
                k_per_category=3,
            )
            return {"retrieved_docs": docs}
        return _fn

    def make_code_repair(reflexion):
        def _fn(verilog_code, errors):
            fixed = reflexion.propose_fix(
                original_code=verilog_code,
                error_info=errors if isinstance(errors, str) else "\n".join(errors or []),
            )
            extracted = _extract_module(fixed)
            return {"verilog_code": extracted.get("verilog_code", verilog_code)}
        return _fn

    def make_tb_generate(tb_agent):
        def _fn(verilog_code, spec, module_info):
            raw = tb_agent.generate_testbench(
                dut_code=verilog_code,
                specification=spec,
                module_info=module_info,
            )
            extracted = _extract_module(raw)
            # prefer_tb: try module tb specifically
            tb_match = re.search(r'(module\s+tb\b.*?endmodule)', raw, re.DOTALL)
            tb_code = tb_match.group(1).strip() if tb_match else extracted.get("verilog_code", "")
            return {"tb_code": tb_code}
        return _fn

    def make_tb_repair(tb_agent):
        def _fn(tb_code, verilog_code, tb_errors, module_info, spec):
            cumulative = tb_errors if isinstance(tb_errors, str) else "\n\n".join(tb_errors or [])
            raw = tb_agent.fix_testbench(
                dut_code=verilog_code,
                testbench_code=tb_code,
                error_info=cumulative,
                module_info=module_info,
                specification=spec,
            )
            tb_match = re.search(r'(module\s+tb\b.*?endmodule)', raw, re.DOTALL)
            if tb_match:
                return {"tb_code": tb_match.group(1).strip()}
            extracted = _extract_module(raw)
            return {"tb_code": extracted.get("verilog_code", tb_code)}
        return _fn

    def make_debug_dut(debug_agent):
        def _fn(verilog_code, tb_code, sim_result):
            sr = sim_result or {}
            error_context = (
                f"COMPILE ERRORS:\n{sr.get('compile_errors','')}\n\n"
                f"ASSERTION FAILURES:\n" +
                "\n".join(sr.get("assertion_failures", ["(none)"])) +
                f"\n\nSIM OUTPUT:\n{sr.get('sim_output','')[:1000]}"
            )
            fixed = debug_agent.debug_failure(
                dut_code=verilog_code,
                testbench_code=tb_code,
                failing_signal="unknown",
                error_context=error_context,
            )
            extracted = _extract_module(fixed)
            return {"verilog_code": extracted.get("verilog_code", verilog_code)}
        return _fn

    def make_simulate(sim):
        def _fn(verilog_code, tb_code):
            return _simulate_node(verilog_code, tb_code, sim)
        return _fn

    def make_save(out_dir):
        def _fn(verilog_code, tb_code, spec, output_dir):
            return _save_result_node(verilog_code, tb_code, spec, out_dir)
        return _fn

    # ── Accumulate tb_errors as a list across tb_validate → tb_repair cycles ─

    _tb_error_acc: list[str] = []

    def _tb_validate_accumulate(tb_code, verilog_code):
        result = _tb_validate_node(tb_code, verilog_code)
        if not result["tb_ok"]:
            _tb_error_acc.append(result["tb_errors"])
            result["tb_errors"] = _tb_error_acc
        return result

    # ── Register nodes ──────────────────────────────────────────────────────

    graph.add_node(AgentNode(
        name="retrieve_knowledge",
        role="retrieve",
        input_keys=["spec"],
        output_keys=["retrieved_docs"],
        agent_or_fn=make_retrieve(agents["knowledge_base"]),
        model_type="tool",
    ))

    graph.add_node(AgentNode(
        name="generate_code",
        role="generate",
        input_keys=["spec", "retrieved_docs", "errors"],
        output_keys=["raw_code"],
        agent_or_fn=make_generate_code(agents["coder"]),
        model_type="local",
    ))

    graph.add_node(AgentNode(
        name="extract_module",
        role="extract",
        input_keys=["raw_code"],
        output_keys=["verilog_code", "extract_ok"],
        agent_or_fn=_extract_module,
        model_type="pure",
    ))

    graph.add_node(AgentNode(
        name="syntax_check",
        role="syntax_check",
        input_keys=["verilog_code"],
        output_keys=["syntax_ok", "errors"],
        agent_or_fn=_syntax_check_node,
        model_type="tool",
    ))

    graph.add_node(AgentNode(
        name="quick_fix",
        role="syntax_fix",
        input_keys=["verilog_code", "errors"],
        output_keys=["verilog_code", "quick_fix_rules"],
        agent_or_fn=_quick_fix_node,
        model_type="pure",
    ))

    graph.add_node(AgentNode(
        name="code_repair",
        role="code_repair",
        input_keys=["verilog_code", "errors"],
        output_keys=["verilog_code"],
        agent_or_fn=make_code_repair(agents["reflexion"]),
        model_type="online",
    ))

    graph.add_node(AgentNode(
        name="parse_interface",
        role="parse",
        input_keys=["verilog_code"],
        output_keys=["module_info", "parse_ok"],
        agent_or_fn=_parse_interface,
        model_type="pure",
    ))

    graph.add_node(AgentNode(
        name="tb_generate",
        role="tb_generate",
        input_keys=["verilog_code", "spec", "module_info"],
        output_keys=["tb_code"],
        agent_or_fn=make_tb_generate(agents["tb"]),
        model_type="online",
    ))

    graph.add_node(AgentNode(
        name="tb_validate",
        role="tb_validate",
        input_keys=["tb_code", "verilog_code"],
        output_keys=["tb_ok", "tb_errors"],
        agent_or_fn=_tb_validate_accumulate,
        model_type="tool",
    ))

    graph.add_node(AgentNode(
        name="tb_repair",
        role="tb_repair",
        input_keys=["tb_code", "verilog_code", "tb_errors", "module_info", "spec"],
        output_keys=["tb_code"],
        agent_or_fn=make_tb_repair(agents["tb"]),
        model_type="online",
    ))

    graph.add_node(AgentNode(
        name="simulate",
        role="simulate",
        input_keys=["verilog_code", "tb_code"],
        output_keys=["sim_result"],
        agent_or_fn=make_simulate(simulator),
        model_type="tool",
    ))

    graph.add_node(AgentNode(
        name="debug_dut",
        role="debug",
        input_keys=["verilog_code", "tb_code", "sim_result"],
        output_keys=["verilog_code"],
        agent_or_fn=make_debug_dut(agents["debug"]),
        model_type="online",
    ))

    graph.add_node(AgentNode(
        name="save_result",
        role="save",
        input_keys=["verilog_code", "tb_code", "spec", "output_dir"],
        output_keys=["output_file", "success"],
        agent_or_fn=make_save(output_dir),
        model_type="pure",
    ))

    # ── Set entry ───────────────────────────────────────────────────────────
    graph.set_entry("retrieve_knowledge")

    # ── Edges ───────────────────────────────────────────────────────────────

    # Knowledge → code generation
    graph.add_edge("retrieve_knowledge", "generate_code")
    graph.add_edge("generate_code", "extract_module")
    graph.add_edge("extract_module", "syntax_check")

    # Syntax check routing
    graph.add_edge(
        "syntax_check", "parse_interface",
        condition=lambda ctx: bool(ctx.get("syntax_ok")),
        label="syntax PASS",
    )
    graph.add_edge(
        "syntax_check", "quick_fix",
        condition=lambda ctx: not ctx.get("syntax_ok") and ctx.visits("syntax_check") <= 2,
        label="syntax FAIL, try quick_fix",
    )
    graph.add_edge(
        "syntax_check", "code_repair",
        condition=lambda ctx: not ctx.get("syntax_ok") and ctx.visits("syntax_check") > 2,
        label="syntax FAIL, escalate to LLM repair",
    )

    # Quick fix loops back to syntax check
    graph.add_edge("quick_fix", "syntax_check", label="re-check after quick_fix")

    # Code repair loops back to syntax check
    graph.add_edge("code_repair", "syntax_check", label="re-check after LLM repair")

    # Interface → TB generation
    graph.add_edge("parse_interface", "tb_generate")
    graph.add_edge("tb_generate", "tb_validate")

    # TB validate routing
    graph.add_edge(
        "tb_validate", "simulate",
        condition=lambda ctx: bool(ctx.get("tb_ok")),
        label="TB valid",
    )
    graph.add_edge(
        "tb_validate", "tb_repair",
        condition=lambda ctx: not ctx.get("tb_ok") and ctx.visits("tb_validate") <= 3,
        label="TB invalid, repair",
    )
    # If tb_validate visited > 3 times with failures, the graph exits (terminal — no more edges)

    # TB repair → re-validate
    graph.add_edge("tb_repair", "tb_validate", label="re-validate after repair")

    # Simulation routing
    graph.add_edge(
        "simulate", "save_result",
        condition=lambda ctx: bool((ctx.get("sim_result") or {}).get("passed")),
        label="sim PASS",
    )
    graph.add_edge(
        "simulate", "debug_dut",
        condition=lambda ctx: (
            not (ctx.get("sim_result") or {}).get("passed")
            and not (ctx.get("sim_result") or {}).get("compile_errors")
            and ctx.visits("debug_dut") < 2
        ),
        label="assertion fail, try DUT debug",
    )
    graph.add_edge(
        "simulate", "tb_repair",
        condition=lambda ctx: (
            not (ctx.get("sim_result") or {}).get("passed")
            and (
                bool((ctx.get("sim_result") or {}).get("compile_errors"))
                or ctx.visits("debug_dut") >= 2
            )
        ),
        label="compile error or DUT debug exhausted → TB repair",
    )

    # DUT debug → re-simulate
    graph.add_edge("debug_dut", "simulate", label="re-simulate after DUT fix")

    # save_result is terminal (no outgoing edges)

    return graph
