"""
VerilogMaker Framework - Main Orchestrator.

Simplified pipeline:
  1. Generate Verilog code (CoderAgent)
  2. Verify syntax (iverilog / pure-Python checker)
  3. If errors, ReflexionAgent proposes a fix
  4. Repeat up to max_attempts
"""

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

# Suppress noisy library INFO logs
os.environ["TRANSFORMERS_VERBOSITY"] = "error"
os.environ["ACCELERATE_LOG_LEVEL"] = "warning"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("huggingface_hub").setLevel(logging.WARNING)
logging.getLogger("sentence_transformers").setLevel(logging.WARNING)
logging.getLogger("transformers.modeling_utils").setLevel(logging.ERROR)
logging.getLogger("accelerate").setLevel(logging.WARNING)
logging.getLogger("faiss").setLevel(logging.WARNING)

from verilog_gen.agent.react_engine import ToolRegistry, Observation
from verilog_gen.agent.gemini_client import GeminiClient
from verilog_gen.agent.ollama_client import OllamaClient
from verilog_gen.agent.multi_agent import CoderAgent, ReflexionAgent, DebugAgent, TestbenchAgent
from verilog_gen.vector_db.knowledge_base import VerilogKnowledgeBase
from verilog_gen.tools.verilog_tools import (
    VerilogSyntaxChecker, VerilogSimulator, ASTWaveformTracer, VerilogKnowledgeRetriever
)
from verilog_gen.tools.quick_fixer import VerilogQuickFixer
from verilog_gen.tools.module_parser import parse_module, ModuleInterface

logger = logging.getLogger(__name__)


class PipelineStage(Enum):
    """Stages in the Verilog generation pipeline."""
    INIT = "init"
    RETRIEVE_KNOWLEDGE = "retrieve_knowledge"
    GENERATE = "generate"
    VERIFY = "verify"
    REFLEXION = "reflexion"
    DEBUG = "debug"
    COMPLETE = "complete"
    FAILED = "failed"


@dataclass
class GenerationResult:
    """Result from a Verilog generation attempt."""
    specification: str
    verilog_code: str = ""
    testbench_code: str = ""
    pipeline_stage: PipelineStage = PipelineStage.INIT
    success: bool = False
    iterations: int = 0
    max_iterations: int = 5
    diagnostics: dict = field(default_factory=dict)
    error_messages: list[str] = field(default_factory=list)
    retrieved_knowledge: list[dict] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    output_file: str = ""

    def to_dict(self) -> dict:
        return {
            "specification": self.specification,
            "success": self.success,
            "pipeline_stage": self.pipeline_stage.value,
            "iterations": self.iterations,
            "retrieved_knowledge_count": len(self.retrieved_knowledge),
            "error_count": len(self.error_messages),
            "timestamp": self.timestamp,
            "output_file": self.output_file
        }


@dataclass
class SimulationResult:
    """Result from a simulation run (Task 6)."""

    verilog_file: str
    testbench_file: Optional[str] = None
    dut_code: str = ""
    testbench_code: str = ""
    # Top-level outcome
    passed: bool = False
    # Simulator detail
    compile_success: bool = False
    sim_success: bool = False
    assertion_failures: list[str] = field(default_factory=list)
    vcd_file: Optional[str] = None
    sim_output: str = ""
    compile_errors: str = ""
    timed_out: bool = False
    # Retry bookkeeping
    iterations: int = 0
    error_messages: list[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> dict:
        return {
            "verilog_file": self.verilog_file,
            "testbench_file": self.testbench_file,
            "passed": self.passed,
            "compile_success": self.compile_success,
            "sim_success": self.sim_success,
            "assertion_failures": self.assertion_failures,
            "vcd_file": self.vcd_file,
            "sim_output": self.sim_output,
            "compile_errors": self.compile_errors,
            "iterations": self.iterations,
            "error_count": len(self.error_messages),
            "timestamp": self.timestamp,
        }


class VerilogMaker:
    """
    Main orchestrator for Verilog code generation.

    Simplified pipeline:
      1. Retrieve relevant knowledge from vector DB
      2. Generate Verilog code directly (no planning)
      3. Check syntax with iverilog / pure-Python checker
      4. If syntax errors, ReflexionAgent proposes a complete fix
      5. Repeat up to max_attempts

    Usage:
        vm = VerilogMaker()
        result = vm.generate("Create a 16-depth FIFO with 8-bit data")
        print(result.verilog_code)
    """

    def __init__(
        self,
        model: str = "gemini-2.5-flash",
        backend: str = "gemini",
        ollama_base_url: str = "http://localhost:11434",
        ollama_model: str = "qwen2.5:7b",
        ollama_timeout: int = 600,
        debug_model: str = "gemini-2.5-flash",
        output_dir: str = "output",
        persist_kb: bool = True,
        kb_dir: str = "knowledge_base",
        max_code_attempts: int = 5,
        max_debug_iterations: int = 5,
        temperature: float = 0.7
    ):
        """
        Args:
            model: Model name for the primary backend.
            backend: 'gemini', 'ollama', or 'hybrid'.
                     - gemini: all agents use Gemini API.
                     - ollama: all agents use local Ollama.
                     - hybrid: CoderAgent uses local Ollama (ollama_model),
                               ReflexionAgent and DebugAgent use Gemini (debug_model).
            ollama_base_url: Ollama server URL.
            ollama_model: Model for local generation in hybrid mode.
            debug_model: Gemini model for debug/reflexion in hybrid mode.
        """
        # Configuration
        self.model = model
        self.backend = backend
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.kb_dir = Path(kb_dir) if persist_kb else None
        self.max_code_attempts = max_code_attempts
        self.max_debug_iterations = max_debug_iterations

        # Initialize LLM clients
        if backend == "ollama":
            self.llm_client = OllamaClient(
                base_url=ollama_base_url,
                default_model=model,
                temperature=temperature,
                timeout=ollama_timeout,
            )
            coder_client = self.llm_client
            coder_model = model
            debugger_client = self.llm_client
            debugger_model = model

        elif backend == "hybrid":
            # Local model for generation, online model for debug/fix
            self.llm_client = OllamaClient(
                base_url=ollama_base_url,
                default_model=ollama_model,
                temperature=temperature,
                timeout=ollama_timeout,
            )
            self._debug_client = GeminiClient(
                default_model=debug_model,
                temperature=temperature
            )
            coder_client = self.llm_client
            coder_model = ollama_model
            debugger_client = self._debug_client
            debugger_model = debug_model
            logger.info(
                f"Hybrid mode: coder={ollama_model} (ollama), "
                f"debug/reflexion={debug_model} (gemini)"
            )

        else:  # gemini (default)
            self.llm_client = GeminiClient(
                default_model=model,
                temperature=temperature
            )
            coder_client = self.llm_client
            coder_model = model
            debugger_client = self.llm_client
            debugger_model = model

        # Initialize knowledge base
        kb_persist_dir = str(self.kb_dir) if self.kb_dir else None
        self.knowledge_base = VerilogKnowledgeBase(persist_dir=kb_persist_dir)
        self.knowledge_base.load_default_knowledge()

        # Initialize tools
        self.tool_registry = self._setup_tools()

        # Initialize agents — coder uses local client, reflexion/debug use debugger client
        self.coder = CoderAgent(
            llm_client=coder_client,
            tool_registry=self.tool_registry,
            model=coder_model,
            max_steps=3
        )
        self.reflexion = ReflexionAgent(
            llm_client=debugger_client,
            tool_registry=self.tool_registry,
            model=debugger_model,
            max_steps=6
        )
        self.debug = DebugAgent(
            llm_client=debugger_client,
            tool_registry=self.tool_registry,
            model=debugger_model,
            max_steps=8
        )
        self.quick_fixer = VerilogQuickFixer()

        # Two TestbenchAgent instances for hybrid TB generation:
        #   tb_drafter — local Ollama (free, fast) for the initial draft
        #   tb_refiner — Gemini (accurate) for iterative refinement rounds
        # In pure-ollama or pure-gemini mode both point to the same client.
        self.tb_drafter = TestbenchAgent(
            llm_client=coder_client,
            tool_registry=self.tool_registry,
            model=coder_model,
        )
        self.tb_refiner = TestbenchAgent(
            llm_client=debugger_client,
            tool_registry=self.tool_registry,
            model=debugger_model,
        )

        # Keep a direct simulator reference for the simulate() pipeline.
        # Use the repo-level vcd/ directory so waveforms survive the run.
        _vcd_dir = Path(__file__).resolve().parent.parent / "vcd"
        _vcd_dir.mkdir(parents=True, exist_ok=True)
        self.simulator = VerilogSimulator(work_dir=str(_vcd_dir))

        logger.info(f"VerilogMaker initialized with backend={backend}, model={model}")

    @property
    def testbench_agent(self) -> "TestbenchAgent":
        """Backward-compatible alias — returns tb_drafter."""
        return self.tb_drafter

    def _setup_tools(self) -> ToolRegistry:
        """Initialize and register all tools."""
        registry = ToolRegistry()

        # Syntax checker (iverilog, falls back to pure-Python)
        syntax_checker = VerilogSyntaxChecker(tool="iverilog")
        registry.register("check_syntax", syntax_checker)

        # Lint checker (verilator)
        lint_checker = VerilogSyntaxChecker(tool="verilator")
        registry.register("lint", lint_checker)

        # Simulator
        simulator = VerilogSimulator()
        registry.register("simulate", simulator)

        # AST waveform tracer
        tracer = ASTWaveformTracer()
        registry.register("debug", tracer)

        # Knowledge retriever
        retriever = VerilogKnowledgeRetriever(self.knowledge_base)
        registry.register("retrieve_knowledge", retriever)

        logger.info(f"Tools registered: {registry.list_tools()}")
        return registry

    def generate(self, specification: str) -> GenerationResult:
        """
        Generate Verilog code from a specification.

        Pipeline:
        1. Retrieve relevant knowledge from vector DB
        2. Decompose spec into sub-modules (hierarchical)
        3. If decomposed: generate each sub-module, concatenate, verify
           If single-module: generate + verify + reflexion loop
        4. Debug (if testbench present and code failed)

        Args:
            specification: Natural language description of the module

        Returns:
            GenerationResult with code and metadata
        """
        logger.info(f"Starting generation for: {specification[:100]}...")

        result = GenerationResult(specification=specification)
        start_time = time.time()

        try:
            # Stage 1: Knowledge Retrieval
            result = self._retrieve_knowledge(result)

            # Stage 2: Decompose + Generate
            sub_modules = self._decompose_spec(specification)

            if len(sub_modules) >= 2:
                # Hierarchical path: generate each sub-module independently
                result = self._generate_hierarchical(result, sub_modules)
            else:
                # Single-module path: original flow
                result = self._generate_and_verify(result)

            # Stage 3: Debug (if we have a testbench)
            if result.testbench_code and not result.success:
                result = self._debug(result)

            # Finalize
            result.pipeline_stage = PipelineStage.COMPLETE
            result.success = result.diagnostics.get("syntax_pass", False)
            result.output_file = self._save_result(result)

            elapsed = time.time() - start_time
            logger.info(
                f"Generation complete in {elapsed:.1f}s: "
                f"success={result.success}, file={result.output_file}"
            )

        except Exception as e:
            logger.error(f"Generation failed with exception: {e}", exc_info=True)
            result.pipeline_stage = PipelineStage.FAILED
            result.error_messages.append(str(e))

        return result

    # ──────────────────────────────────────────────────────────────────────
    # Hierarchical decomposition + generation
    # ──────────────────────────────────────────────────────────────────────

    def _decompose_spec(self, specification: str) -> list[dict]:
        """Ask the LLM to decompose *specification* into sub-modules.

        In hybrid mode, uses the Gemini client for JSON reliability.
        Returns an empty list if decomposition is not warranted.
        """
        # Choose the best client for JSON output
        if self.backend == "hybrid":
            dec_client = self._debug_client
            dec_model = self._debug_client.default_model
        else:
            dec_client = self.llm_client
            dec_model = self.model

        return self.coder.decompose_spec(
            specification=specification,
            decomposition_client=dec_client,
            decomposition_model=dec_model,
        )

    def _generate_hierarchical(
        self,
        result: GenerationResult,
        sub_modules: list[dict],
    ) -> GenerationResult:
        """Generate each sub-module independently and concatenate.

        Sub-modules are ordered leaf-first, top-last (as returned by
        decompose_spec).  Each sub-module is generated via the existing
        ``CoderAgent.generate_code()`` and individually syntax-checked.
        If a sub-module fails syntax, it goes through the quick-fix +
        reflexion loop (only for that sub-module, not the whole design).

        The concatenated result is then syntax-checked as a whole to
        catch inter-module wiring errors.
        """
        result.pipeline_stage = PipelineStage.GENERATE
        logger.info(
            "Hierarchical generation: %d sub-modules %s",
            len(sub_modules),
            [m["name"] for m in sub_modules],
        )

        # Build enriched prompt with retrieved knowledge
        knowledge_text = "\n\n".join(
            f"[{k['category']}] {k['text']}"
            for k in result.retrieved_knowledge[:5]
        )

        generated_modules: list[str] = []  # code strings, leaf-first order
        generated_interfaces: list[str] = []  # port summaries for top-module context

        for idx, mod_spec in enumerate(sub_modules):
            is_top = idx == len(sub_modules) - 1
            mod_name = mod_spec["name"]
            logger.info(
                "Generating sub-module %d/%d: %s%s",
                idx + 1, len(sub_modules), mod_name,
                " (top)" if is_top else "",
            )

            # Build per-module specification
            spec_parts = [f"MODULE NAME: {mod_name}"]
            spec_parts.append(f"DESCRIPTION:\n{mod_spec['description']}")

            # Ports
            ports = mod_spec.get("ports", [])
            if ports:
                port_lines = []
                for p in ports:
                    w = p.get("width", "")
                    w_str = f" {w}" if w else ""
                    port_lines.append(f"  {p['direction']}{w_str} {p['name']}")
                spec_parts.append("PORTS:\n" + "\n".join(port_lines))

            # Parameters
            params = mod_spec.get("parameters", [])
            if params:
                param_lines = [f"  {p['name']} = {p['default']}" for p in params]
                spec_parts.append("PARAMETERS:\n" + "\n".join(param_lines))

            # For the top module, include child interfaces so the LLM can
            # write correct instantiations
            if is_top and generated_interfaces:
                spec_parts.append(
                    "SUB-MODULE INTERFACES (instantiate these — do NOT re-implement their logic):\n"
                    + "\n\n".join(generated_interfaces)
                )

            if knowledge_text:
                spec_parts.append(f"RELEVANT KNOWLEDGE / PATTERNS:\n{knowledge_text}")

            sub_spec = "\n\n".join(spec_parts)

            # Generate
            raw_code = self.coder.generate_code(sub_spec)
            code = self._extract_verilog_from_response(raw_code)

            if not code:
                result.error_messages.append(f"Sub-module {mod_name}: no code generated")
                continue

            # Per-module syntax check + fix
            code = self._fix_submodule_syntax(code, mod_name, result)
            if code is None:
                # All fix attempts failed — abort hierarchical generation,
                # fall back to single-module path
                logger.warning(
                    "Sub-module %s failed all syntax fix attempts — "
                    "falling back to single-module generation",
                    mod_name,
                )
                return self._generate_and_verify(result)

            generated_modules.append(code)

            # Record interface summary for top-module context
            interface_summary = self._module_interface_summary(code, mod_name)
            generated_interfaces.append(interface_summary)

        if not generated_modules:
            result.error_messages.append("Hierarchical generation: no modules were generated")
            return self._generate_and_verify(result)

        # Concatenate: leaf modules first, top module last
        concatenated = "\n\n".join(generated_modules)
        result.verilog_code = concatenated

        # Final syntax check on the concatenated design
        syntax_obs = self.tool_registry.execute("check_syntax", code=concatenated)
        if syntax_obs.success:
            lint_obs = self.tool_registry.execute("lint", code=concatenated)
            result.diagnostics["syntax_pass"] = True
            result.diagnostics["lint_pass"] = lint_obs.success
            result.diagnostics["lint_output"] = lint_obs.content[:500] if lint_obs.content else ""
            result.diagnostics["hierarchical"] = True
            result.diagnostics["sub_module_count"] = len(generated_modules)
            logger.info(
                "Hierarchical generation succeeded: %d modules, syntax OK",
                len(generated_modules),
            )
        else:
            # Inter-module wiring errors — try reflexion on the whole thing
            logger.warning(
                "Concatenated design has syntax errors: %s",
                syntax_obs.content[:200],
            )
            fixed_code = self.reflexion.propose_fix(
                original_code=concatenated,
                error_info=syntax_obs.content,
            )
            extracted = self._extract_verilog_from_response(fixed_code)
            if not extracted:
                # Try extracting all modules from the reflexion output
                all_mods = self._extract_all_modules(fixed_code)
                if all_mods:
                    extracted = "\n\n".join(all_mods)

            if extracted:
                recheck = self.tool_registry.execute("check_syntax", code=extracted)
                if recheck.success:
                    lint_obs = self.tool_registry.execute("lint", code=extracted)
                    result.verilog_code = extracted
                    result.diagnostics["syntax_pass"] = True
                    result.diagnostics["lint_pass"] = lint_obs.success
                    result.diagnostics["lint_output"] = lint_obs.content[:500] if lint_obs.content else ""
                    result.diagnostics["hierarchical"] = True
                    result.diagnostics["sub_module_count"] = len(generated_modules)
                    result.diagnostics["reflexion_fix_applied"] = True
                    logger.info("Reflexion fixed concatenated design")
                else:
                    result.diagnostics["syntax_pass"] = False
                    result.error_messages.append(
                        f"Hierarchical reflexion fix failed: {recheck.content[:300]}"
                    )
            else:
                result.diagnostics["syntax_pass"] = False
                result.error_messages.append(
                    f"Hierarchical syntax check failed: {syntax_obs.content[:300]}"
                )

        return result

    def _fix_submodule_syntax(
        self, code: str, mod_name: str, result: GenerationResult
    ) -> Optional[str]:
        """Try quick-fix then reflexion for a single sub-module.

        Returns the fixed code, or None if all attempts fail.
        """
        syntax_obs = self.tool_registry.execute("check_syntax", code=code)
        if syntax_obs.success:
            return code

        # Quick fix
        quick_fixed, rules = self.quick_fixer.fix(code, syntax_obs.content)
        if rules:
            qf_check = self.tool_registry.execute("check_syntax", code=quick_fixed)
            if qf_check.success:
                logger.info("Sub-module %s: quick-fix resolved with %s", mod_name, rules)
                return quick_fixed
            code = quick_fixed
            error_for_fix = qf_check.content
        else:
            error_for_fix = syntax_obs.content

        # Reflexion (up to 2 attempts for a single sub-module)
        for attempt in range(2):
            fixed = self.reflexion.propose_fix(
                original_code=code,
                error_info=error_for_fix,
            )
            extracted = self._extract_verilog_from_response(fixed)
            if not extracted:
                continue
            recheck = self.tool_registry.execute("check_syntax", code=extracted)
            if recheck.success:
                logger.info("Sub-module %s: reflexion fix succeeded on attempt %d", mod_name, attempt + 1)
                return extracted
            code = extracted
            error_for_fix = recheck.content
            result.error_messages.append(
                f"Sub-module {mod_name} reflexion attempt {attempt + 1}: {recheck.content[:200]}"
            )

        logger.warning("Sub-module %s: all fix attempts failed", mod_name)
        return None

    @staticmethod
    def _module_interface_summary(code: str, fallback_name: str) -> str:
        """Return a compact text summary of a module's interface from its code.

        Used to give the top-level module context about child interfaces.
        """
        try:
            mi = parse_module(code)
            return mi.format_for_prompt()
        except ValueError:
            return f"Module: {fallback_name}\n(interface could not be parsed)"

    def _retrieve_knowledge(self, result: GenerationResult) -> GenerationResult:
        """Retrieve relevant knowledge from vector DB."""
        result.pipeline_stage = PipelineStage.RETRIEVE_KNOWLEDGE
        logger.info("Retrieving knowledge...")

        knowledge = self.knowledge_base.search_by_category(
            query=result.specification,
            categories=["code_snippet", "pattern", "signal", "verification"],
            k_per_category=3
        )

        result.retrieved_knowledge = knowledge
        logger.info(f"Retrieved {len(knowledge)} knowledge entries")
        return result

    def _generate_and_verify(self, result: GenerationResult) -> GenerationResult:
        """
        Generate Verilog code and verify syntax.
        If syntax errors, use ReflexionAgent to fix them.
        """
        result.pipeline_stage = PipelineStage.GENERATE
        logger.info(f"Generating code (max attempts: {self.max_code_attempts})...")

        # Build enriched prompt with retrieved knowledge
        knowledge_text = "\n\n".join(
            f"[{k['category']}] {k['text']}"
            for k in result.retrieved_knowledge[:5]
        )

        accumulated_errors: list[str] = []
        # When set, skip the coder and pass this code directly to reflexion
        reflexion_retry_code: Optional[str] = None

        for attempt in range(self.max_code_attempts):
            logger.info(f"Code attempt {attempt + 1}/{self.max_code_attempts}")
            result.iterations = attempt + 1

            if reflexion_retry_code is not None:
                # Previous reflexion fix still had errors — retry reflexion on it
                # without going back to the weaker coder model.
                # Skip the redundant syntax check — we already know it fails.
                code = reflexion_retry_code
                reflexion_retry_code = None
                logger.info(f"Retrying reflexion on partially-fixed code (attempt {attempt + 1})")

                # Try quick fixer first on the known-broken code
                error_for_reflexion = accumulated_errors[-1] if accumulated_errors else ""
                quick_fixed, rules = self.quick_fixer.fix(code, error_for_reflexion)
                if rules:
                    qf_check = self.tool_registry.execute("check_syntax", code=quick_fixed)
                    if qf_check.success:
                        lint_obs = self.tool_registry.execute("lint", code=quick_fixed)
                        result.verilog_code = quick_fixed
                        result.diagnostics["syntax_pass"] = True
                        result.diagnostics["lint_pass"] = lint_obs.success
                        result.diagnostics["lint_output"] = lint_obs.content[:500] if lint_obs.content else ""
                        result.diagnostics["quick_fix_applied"] = rules
                        logger.info(f"QuickFixer resolved reflexion-retry attempt {attempt + 1} with rules: {rules}")
                        return result
                    else:
                        code = quick_fixed
                        error_for_reflexion = qf_check.content

                # Go straight to reflexion — do NOT re-run syntax check
                if attempt < self.max_code_attempts - 1:
                    logger.info(f"Reflexion fixing attempt {attempt + 1} (retry)...")
                    fixed_code = self.reflexion.propose_fix(
                        original_code=code,
                        error_info=error_for_reflexion
                    )
                    extracted = self._extract_verilog_from_response(fixed_code)
                    if extracted:
                        recheck = self.tool_registry.execute("check_syntax", code=extracted)
                        if recheck.success:
                            lint_obs = self.tool_registry.execute("lint", code=extracted)
                            result.verilog_code = extracted
                            result.diagnostics["syntax_pass"] = True
                            result.diagnostics["lint_pass"] = lint_obs.success
                            result.diagnostics["lint_output"] = lint_obs.content[:500] if lint_obs.content else ""
                            result.diagnostics["reflexion_fix_applied"] = True
                            logger.info(f"Reflexion fix succeeded on retry attempt {attempt + 1}")
                            return result
                        else:
                            recheck_error = recheck.content[:300]
                            logger.warning(f"Reflexion retry fix also failed: {recheck_error}")
                            result.error_messages.append(f"Reflexion retry: {recheck_error}")
                            accumulated_errors.append(recheck_error)
                            reflexion_retry_code = extracted
                            result.verilog_code = extracted
                    else:
                        logger.warning(f"Reflexion returned no extractable Verilog on retry attempt {attempt + 1}")
                        reflexion_retry_code = code
                continue
            else:
                # Build specification with knowledge context and accumulated error feedback
                context_parts = []
                if knowledge_text:
                    context_parts.append(f"RELEVANT KNOWLEDGE / PATTERNS:\n{knowledge_text}")
                if accumulated_errors:
                    context_parts.append(
                        "PREVIOUS ATTEMPTS FAILED — AVOID THESE MISTAKES:\n"
                        + "\n".join(f"- {e}" for e in accumulated_errors[-3:])
                    )

                if context_parts:
                    spec_with_context = (
                        f"SPECIFICATION:\n{result.specification}\n\n"
                        + "\n\n".join(context_parts)
                    )
                else:
                    spec_with_context = result.specification

                # Generate code
                raw_code = self.coder.generate_code(spec_with_context)

                # Extract clean Verilog module from LLM response
                code = self._extract_verilog_from_response(raw_code)
                if not code and raw_code:
                    code = raw_code  # Fallback

                if not code:
                    result.error_messages.append(f"Attempt {attempt+1}: No code generated")
                    continue

            result.verilog_code = code

            # Syntax check (iverilog)
            syntax_obs = self.tool_registry.execute("check_syntax", code=code)

            if syntax_obs.success:
                # Run verilator lint (non-blocking — records warnings)
                lint_obs = self.tool_registry.execute("lint", code=code)
                result.diagnostics["syntax_pass"] = True
                result.diagnostics["lint_pass"] = lint_obs.success
                result.diagnostics["lint_output"] = lint_obs.content[:500] if lint_obs.content else ""

                if lint_obs.success:
                    logger.info(f"Code generation succeeded on attempt {attempt + 1} (syntax + lint OK)")
                else:
                    logger.info(f"Code generation succeeded on attempt {attempt + 1} (syntax OK, lint warnings)")

                return result
            else:
                logger.warning(f"Syntax check failed (attempt {attempt+1}): {syntax_obs.content[:200]}")
                result.diagnostics["syntax_pass"] = False
                error_summary = syntax_obs.content[:300]
                result.error_messages.append(f"Attempt {attempt+1}: {error_summary}")
                accumulated_errors.append(error_summary)

                # If this isn't the last attempt, try to fix
                if attempt < self.max_code_attempts - 1:

                    # ── Step A: deterministic quick fixer (free, instant) ──
                    quick_fixed, rules = self.quick_fixer.fix(code, syntax_obs.content)
                    if rules:
                        qf_check = self.tool_registry.execute("check_syntax", code=quick_fixed)
                        if qf_check.success:
                            lint_obs = self.tool_registry.execute("lint", code=quick_fixed)
                            result.verilog_code = quick_fixed
                            result.diagnostics["syntax_pass"] = True
                            result.diagnostics["lint_pass"] = lint_obs.success
                            result.diagnostics["lint_output"] = lint_obs.content[:500] if lint_obs.content else ""
                            result.diagnostics["quick_fix_applied"] = rules
                            logger.info(f"QuickFixer resolved attempt {attempt + 1} with rules: {rules}")
                            return result
                        else:
                            # Quick fix helped partially — use as baseline for reflexion
                            logger.info(f"QuickFixer applied rules {rules} but syntax still failing; handing to reflexion")
                            code = quick_fixed
                            result.verilog_code = quick_fixed
                            error_for_reflexion = qf_check.content
                    else:
                        error_for_reflexion = syntax_obs.content

                    # ── Step B: LLM reflexion (only if quick fixer didn't fully solve it) ──
                    logger.info(f"Reflexion fixing attempt {attempt + 1}...")
                    fixed_code = self.reflexion.propose_fix(
                        original_code=code,
                        error_info=error_for_reflexion
                    )

                    extracted = self._extract_verilog_from_response(fixed_code)
                    if extracted:
                        recheck = self.tool_registry.execute("check_syntax", code=extracted)
                        if recheck.success:
                            # Run lint on fixed code
                            lint_obs = self.tool_registry.execute("lint", code=extracted)
                            result.verilog_code = extracted
                            result.diagnostics["syntax_pass"] = True
                            result.diagnostics["lint_pass"] = lint_obs.success
                            result.diagnostics["lint_output"] = lint_obs.content[:500] if lint_obs.content else ""
                            result.diagnostics["reflexion_fix_applied"] = True
                            logger.info(f"Reflexion fix succeeded on attempt {attempt + 1} (lint: {'OK' if lint_obs.success else 'warnings'})")
                            return result
                        else:
                            recheck_error = recheck.content[:300]
                            logger.warning(f"Reflexion fix also failed: {recheck_error}")
                            result.error_messages.append(f"Reflexion fix: {recheck_error}")
                            accumulated_errors.append(recheck_error)
                            # Next iteration: retry reflexion on this partially-fixed code
                            # rather than discarding it and regenerating from the coder
                            reflexion_retry_code = extracted
                            result.verilog_code = extracted
                    else:
                        # Reflexion returned only explanation text — retry reflexion
                        # on the next iteration using the original broken code.
                        # Do NOT fall back to Ollama (another 4-minute call).
                        logger.warning(
                            f"Reflexion returned no extractable Verilog on attempt {attempt + 1}; "
                            "will retry reflexion on next iteration"
                        )
                        reflexion_retry_code = code

        logger.warning("All code attempts failed")
        return result

    @staticmethod
    def _extract_verilog_from_response(text: str, prefer_tb: bool = False) -> Optional[str]:
        """Extract Verilog module(s) from LLM response.

        The LLM may return a mix of explanation text, markdown code fences,
        JSON wrappers, and code. We extract complete module blocks.

        Args:
            text: Raw LLM response text.
            prefer_tb: When True, try to extract ``module tb`` first before
                falling back to the first module found.  Use for TB responses
                to avoid accidentally grabbing an echoed DUT module.

        Returns the complete module found, or None.
        """
        # Strip model thinking/reasoning blocks (qwen3.5, deepseek-r1, etc.)
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
        text = re.sub(r"<thinking>.*?</thinking>", "", text, flags=re.DOTALL)

        # Strip markdown code fences if present
        text = re.sub(r"```(?:verilog|Verilog|hdl|HDL|systemverilog|SystemVerilog)?\s*\n", "", text)
        text = re.sub(r"```\s*", "", text)

        # Strip common JSON wrappers
        json_match = re.search(
            r'"\s*(?:code|verilog|module_code|output|fixed_code|verilog_code)"\s*:\s*"((?:[^"\\]|\\.)*)"',
            text
        )
        if json_match:
            inner = json_match.group(1)
            inner = inner.replace('\\n', '\n').replace('\\"', '"').replace('\\\\', '\\')
            mod_match = re.search(r'(module\s+\w+.*?endmodule)', inner, re.DOTALL)
            if mod_match:
                return mod_match.group(1).strip()

        # Look for module ... endmodule block (non-greedy first endmodule)
        if prefer_tb:
            # Try module tb specifically first to avoid grabbing an echoed DUT
            tb_match = re.search(r'(module\s+tb\b.*?endmodule)', text, re.DOTALL)
            if tb_match:
                return tb_match.group(1).strip()
        match = re.search(r'(module\s+\w+.*?endmodule)', text, re.DOTALL)
        if match:
            return match.group(1).strip()

        # Fallback: if a module keyword exists but no endmodule, the output
        # was truncated. Return everything from 'module' onward and append
        # 'endmodule' so the syntax checker can report the real errors rather
        # than extraction returning None.
        trunc_match = re.search(r'(module\s+\w+.*)', text, re.DOTALL)
        if trunc_match:
            truncated = trunc_match.group(1).strip()
            if len(truncated) > 50:  # avoid matching stray 'module' in prose
                logger.warning("Module block appears truncated — appending endmodule")
                return truncated + "\nendmodule"

        return None

    @staticmethod
    def _extract_all_modules(text: str) -> list[str]:
        """Extract ALL ``module ... endmodule`` blocks from *text*.

        Used by hierarchical generation to collect the concatenated output
        that contains multiple sub-module definitions.

        Returns a list of module code strings (may be empty).
        """
        # Strip thinking blocks and markdown fences
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
        text = re.sub(r"<thinking>.*?</thinking>", "", text, flags=re.DOTALL)
        text = re.sub(r"```(?:verilog|Verilog|hdl|HDL|systemverilog|SystemVerilog)?\s*\n", "", text)
        text = re.sub(r"```\s*", "", text)

        return [m.strip() for m in re.findall(r'module\s+\w+.*?endmodule', text, re.DOTALL)]

    @staticmethod
    def _is_complete_module(code: str) -> bool:
        """Return True if *code* looks like a complete Verilog module.

        Rejects truncated extractions that ``_extract_verilog_from_response``
        may produce from LLM prose containing stray ``module`` keywords.
        """
        if not code:
            return False
        stripped = code.strip()
        # Must start with 'module' and end with 'endmodule'
        if not re.match(r"module\s+\w+", stripped):
            return False
        if not stripped.rstrip(";").rstrip().endswith("endmodule"):
            return False
        # Must contain at least one port or assignment (not just a skeleton)
        if len(stripped.splitlines()) < 3:
            return False
        return True

    @staticmethod
    def _is_valid_tb(tb_code: str, dut_code: str) -> tuple[bool, str]:
        """Apply structural checks then iverilog -t null on DUT + TB.

        Structural checks run first (regex-based, always available) so that
        clear, actionable messages are returned even when the code has compile
        errors.  iverilog is the final gate for complete syntax validation.

        Returns (valid: bool, error_msg: str).  The DUT must be included so
        that the module instantiation inside the TB resolves correctly.
        """
        import tempfile, subprocess, os

        # ── Structural checks (run FIRST — before iverilog) ───────────────
        issues: list[str] = []

        # 1. Module is named 'tb'
        if not re.search(r'module\s+tb\b', tb_code):
            issues.append("STRUCTURAL: testbench module must be named 'tb'")

        # 2. Has $finish
        if '$finish' not in tb_code:
            issues.append("STRUCTURAL: missing $finish — simulation will hang")

        # 3. Has assertions
        if not any(kw in tb_code for kw in ('fail_count', 'FAIL', '$error', 'assert')):
            issues.append("STRUCTURAL: no assertions found — testbench is not self-checking")

        # 4. DUT is instantiated
        dut_name_match = re.search(r'module\s+(\w+)', dut_code)
        if dut_name_match and dut_name_match.group(1) not in tb_code:
            issues.append(
                f"STRUCTURAL: testbench does not instantiate DUT module "
                f"'{dut_name_match.group(1)}'"
            )

        # 5. No bare multi-statement tasks (Verilog-2001 violation)
        for task_body in re.findall(
            r'task\s+\w+[^;]*;(.*?)endtask', tb_code, re.DOTALL
        ):
            stripped = task_body.strip()
            if stripped and not re.match(r'^\s*begin\b', stripped):
                stmt_lines = [
                    l.strip() for l in task_body.splitlines()
                    if l.strip() and not l.strip().startswith('//')
                ]
                if len(stmt_lines) > 1:
                    issues.append(
                        "STRUCTURAL: task needs begin/end for multiple statements (Verilog-2001)"
                    )
                    break

        # 6. No SystemVerilog-only constructs
        for construct, msg in [
            ('logic ', "STRUCTURAL: 'logic' type requires SystemVerilog — use 'reg' or 'wire'"),
            ('always_ff', "STRUCTURAL: 'always_ff' requires SystemVerilog — use 'always @(posedge ...)'"),
            ('always_comb', "STRUCTURAL: 'always_comb' requires SystemVerilog — use 'always @(*)'"),
            ('always_latch', "STRUCTURAL: 'always_latch' requires SystemVerilog"),
        ]:
            if construct in tb_code:
                issues.append(msg)
                break

        # 7. No unbounded while loops (causes timeout if DUT output never changes)
        #    A while loop is acceptable only if it contains a $finish or a counter
        #    inside its body. Flag any plain `while (signal === value)` without
        #    a guard.
        for m in re.finditer(r'while\s*\([^)]*\)\s*begin(.*?)end', tb_code, re.DOTALL):
            body = m.group(1)
            if '$finish' not in body and not re.search(r'\w+\s*[+\-]=|=\s*\w+\s*\+', body):
                issues.append(
                    "STRUCTURAL: unbounded 'while' loop detected — use a bounded "
                    "'repeat(N) @(posedge clk)' wait instead to avoid simulation timeout"
                )
                break
        # Also catch single-statement while loops: while (x) @(posedge clk);
        for m in re.finditer(r'while\s*\(([^)]*)\)\s*@\s*\(', tb_code):
            issues.append(
                "STRUCTURAL: unbounded 'while' loop detected — use a bounded "
                "'repeat(N) @(posedge clk)' wait instead to avoid simulation timeout"
            )
            break

        # 8. No variable declarations inside procedural blocks (Verilog-2001 violation)
        #    `reg`/`integer`/`real`/`time` inside `initial begin...end` or
        #    `always begin...end` is SystemVerilog syntax. iverilog rejects it
        #    with an unhelpful "syntax error" on the declaration line.
        for block_m in re.finditer(
            r'(?:initial|always\b[^;@(]*)\s*begin\b(.*?)(?=\bend\b)',
            tb_code, re.DOTALL
        ):
            body = block_m.group(1)
            if re.search(r'^\s*(reg|integer|real|time)\b', body, re.MULTILINE):
                issues.append(
                    "STRUCTURAL: variable declarations (reg/integer/real/time) inside "
                    "initial/always blocks require SystemVerilog — move ALL variable "
                    "declarations to module level, before the first initial/always block"
                )
                break

        if issues:
            return False, "\n".join(issues)

        # ── iverilog syntax check (final gate) ────────────────────────────
        dut_path: Optional[str] = None
        tb_path: Optional[str] = None
        try:
            dut_f = tempfile.NamedTemporaryFile(mode="w", suffix="_dut.v", delete=False)
            tb_f  = tempfile.NamedTemporaryFile(mode="w", suffix="_tb.v",  delete=False)
            dut_f.write(dut_code); dut_f.close()
            tb_f.write(tb_code);   tb_f.close()
            dut_path = dut_f.name
            tb_path  = tb_f.name

            proc = subprocess.run(
                ["iverilog", "-t", "null", dut_path, tb_path],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode != 0:
                return False, proc.stderr.strip()
        except FileNotFoundError:
            pass  # iverilog not installed — structural checks already passed
        except subprocess.TimeoutExpired:
            return False, "iverilog syntax check timed out"
        finally:
            for p in (dut_path, tb_path):
                if p:
                    try:
                        os.unlink(p)
                    except OSError:
                        pass

        return True, ""

    def _debug(self, result: GenerationResult) -> GenerationResult:
        """Debug functional failures."""
        result.pipeline_stage = PipelineStage.DEBUG
        logger.info("Debugging functional failures...")

        if not result.verilog_code or not result.testbench_code:
            return result

        debug_result = self.debug.debug_failure(
            dut_code=result.verilog_code,
            testbench_code=result.testbench_code,
            max_iterations=self.max_debug_iterations
        )

        result.diagnostics["debug_result"] = debug_result
        return result

    def _save_result(self, result: GenerationResult) -> str:
        """Save the generation result to disk."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Save Verilog code
        v_file = self.output_dir / f"design_{timestamp}.v"
        if result.verilog_code:
            with open(v_file, "w") as f:
                f.write("// VerilogMaker Generated Code\n")
                spec_commented = "\n".join(
                    f"// {line}" for line in result.specification.splitlines()
                )
                f.write(f"// Specification:\n{spec_commented}\n")
                f.write(f"// Timestamp: {result.timestamp}\n")
                f.write(f"// Success: {result.success}\n")
                f.write(f"// Model: {self.model}\n")
                f.write("//\n\n")
                f.write(result.verilog_code)
            logger.info(f"Saved Verilog to {v_file}")

        # Save metadata
        meta_file = self.output_dir / f"metadata_{timestamp}.json"
        with open(meta_file, "w") as f:
            json.dump(result.to_dict(), f, indent=2)

        return str(v_file)

    def check_connection(self) -> bool:
        """Verify the configured LLM backend(s) are accessible."""
        try:
            primary_ok = self.llm_client.check_connection()
            if self.backend == "hybrid":
                debug_ok = self._debug_client.check_connection()
                if not debug_ok:
                    logger.error("Hybrid mode: cannot connect to Gemini debug client")
                return primary_ok and debug_ok
            return primary_ok
        except Exception:
            logger.error(f"Cannot connect to {self.backend} backend")
            return False

    def check_ollama_connection(self) -> bool:
        """Alias for check_connection() for backwards compatibility."""
        return self.check_connection()

    # ──────────────────────────────────────────────────────────────────────
    # Task 6 — Simulation pipeline
    # ──────────────────────────────────────────────────────────────────────

    def simulate(
        self,
        verilog_file: str,
        testbench_file: Optional[str] = None,
        specification: str = "",
    ) -> "SimulationResult":
        """Simulate a Verilog DUT, auto-generating a testbench if none is given.

        Pipeline:
          1. Read DUT source from *verilog_file*.
          2. Parse the module interface (``parse_module``).
          3. If *testbench_file* is provided, read it; otherwise ask
             ``TestbenchAgent`` to generate one.
          4. Compile + run with ``VerilogSimulator``.
          5. If compilation or simulation fails, invoke
             ``_fix_simulation_failure()`` for up to 2 DUT fix attempts
             followed by one TB regeneration attempt.
          6. Return a :class:`SimulationResult`.

        Args:
            verilog_file: Path to the Verilog DUT source file.
            testbench_file: Optional path to a pre-written testbench.
                If *None*, a testbench is generated automatically.
            specification: Natural-language description used when generating
                or regenerating the testbench.

        Returns:
            :class:`SimulationResult` with full diagnostics.
        """
        result = SimulationResult(
            verilog_file=verilog_file,
            testbench_file=testbench_file,
        )

        # ── 1. Read DUT ────────────────────────────────────────────────────
        try:
            dut_code = Path(verilog_file).read_text()
        except OSError as exc:
            result.error_messages.append(f"Cannot read DUT file: {exc}")
            return result

        result.dut_code = dut_code

        # ── 2. Parse module interface ──────────────────────────────────────
        module_info: Optional[ModuleInterface] = None
        try:
            module_info = parse_module(dut_code)
            logger.info(f"Parsed DUT module: {module_info.name}")
        except ValueError as exc:
            logger.warning(f"parse_module failed: {exc}; proceeding without interface info")

        # ── 3. Obtain testbench ───────────────────────────────────────────
        tb_is_valid = True  # assume user-provided TBs are valid
        if testbench_file is not None:
            try:
                tb_code = Path(testbench_file).read_text()
                result.testbench_file = testbench_file
            except OSError as exc:
                result.error_messages.append(f"Cannot read testbench file: {exc}")
                return result
        else:
            logger.info("No testbench provided — generating via TestbenchAgent…")
            MAX_TB_ATTEMPTS = 6
            tb_code = None
            tb_is_valid = False
            tb_error_history: list[str] = []

            for tb_attempt in range(MAX_TB_ATTEMPTS):
                if tb_attempt == 0:
                    logger.info("TB draft via Ollama (attempt 1/6)…")
                    raw_tb = self.tb_drafter.generate_testbench(
                        dut_code=dut_code,
                        specification=specification,
                        module_info=module_info,
                    )
                else:
                    logger.info(
                        f"TB refine via Gemini (attempt {tb_attempt + 1}/{MAX_TB_ATTEMPTS}): "
                        f"fixing errors…"
                    )
                    raw_tb = self.tb_refiner.fix_testbench(
                        dut_code=dut_code,
                        testbench_code=tb_code,
                        error_info="\n\n".join(tb_error_history),
                        module_info=module_info,
                        specification=specification,
                    )

                extracted = self._extract_verilog_from_response(raw_tb, prefer_tb=True)
                if not extracted:
                    logger.warning(f"TB attempt {tb_attempt + 1}: extraction returned nothing")
                    continue

                tb_valid, tb_err = self._is_valid_tb(extracted, dut_code)
                if tb_valid:
                    tb_code = extracted
                    tb_is_valid = True
                    logger.info(f"TB generation succeeded on attempt {tb_attempt + 1}")
                    break
                else:
                    logger.warning(
                        f"TB attempt {tb_attempt + 1} has syntax errors: {tb_err[:200]}"
                    )
                    tb_code = extracted  # keep for fix_testbench on next iteration
                    tb_error_history.append(
                        f"=== Attempt {tb_attempt + 1} errors ===\n{tb_err}"
                    )

            if tb_code is None:
                result.error_messages.append("All TB generation attempts failed")
                return result

        result.testbench_code = tb_code

        # ── 4. Compile + simulate ──────────────────────────────────────────
        result = self._run_simulation(result)

        # ── 5. Fix loop if needed ─────────────────────────────────────────
        if not result.passed:
            result = self._fix_simulation_failure(
                result, module_info=module_info, specification=specification,
                tb_was_invalid=not tb_is_valid,
            )

        logger.info(
            f"simulate() finished: passed={result.passed}, "
            f"iterations={result.iterations}"
        )
        return result

    def _run_simulation(self, result: "SimulationResult") -> "SimulationResult":
        """Run compile+simulate and populate *result* in place."""
        obs = self.simulator.execute(
            dut_code=result.dut_code,
            testbench_code=result.testbench_code,
        )
        meta = obs.metadata or {}
        result.compile_success = meta.get("compile_success", False)
        result.sim_success = meta.get("sim_success", False)
        result.assertion_failures = meta.get("assertion_failures", [])
        result.vcd_file = meta.get("vcd_file")
        result.sim_output = meta.get("sim_output", "")
        result.compile_errors = meta.get("compile_errors", "")
        result.timed_out = meta.get("timed_out", False)
        result.passed = obs.success
        if not obs.success:
            result.error_messages.append(obs.content[:500])
        return result

    def _fix_simulation_failure(
        self,
        result: "SimulationResult",
        module_info: Optional[ModuleInterface],
        specification: str,
        tb_was_invalid: bool = False,
    ) -> "SimulationResult":
        """Attempt to repair a failing simulation.

        Strategy:
          - If the failure is a *compile error* or the initial TB was
            known-invalid, the DUT already passed syntax — the problem
            is the testbench.  Skip DUT fixes and go straight to TB
            regeneration (up to 3 attempts).
          - If the failure is a *runtime assertion failure*, try up to
            2 DUT fixes via DebugAgent, then fall back to TB
            regeneration (up to 3 attempts).

        The result is updated in place and returned.
        """
        MAX_DUT_FIXES = 2
        dut_code = result.dut_code
        original_dut_code = dut_code  # save for rollback if all fixes fail

        # Determine DUT fix budget:
        # - Compile error or invalid TB → TB is broken, 0 DUT fixes
        # - Simulation timed out → likely stuck DUT FSM, allow all DUT fixes
        # - Assertion failures only (compile_success=True, no timeout) → allow
        #   exactly 1 DUT fix first.  This catches common DUT bugs such as
        #   wrong timing constants (e.g. BIT_COUNTER_VAL=2000 instead of 434)
        #   before spending all rounds on TB regeneration.  If the DUT is
        #   actually fine, the 1 wasted round is an acceptable trade-off.
        if bool(result.compile_errors) or tb_was_invalid:
            dut_fix_budget = 0
            reason = (
                "initial TB was invalid" if tb_was_invalid else "compile error"
            )
        elif result.timed_out:
            dut_fix_budget = MAX_DUT_FIXES
            reason = f"simulation timed out — trying up to {MAX_DUT_FIXES} DUT fix(es)"
        else:
            dut_fix_budget = MAX_DUT_FIXES
            reason = f"assertion failures — trying up to {MAX_DUT_FIXES} DUT fix(es) before TB regen"

        if dut_fix_budget == 0:
            logger.info(
                "_fix_simulation_failure: %s — skipping DUT fixes, going to TB regeneration",
                reason,
            )
        else:
            logger.info("_fix_simulation_failure: %s", reason)

        for attempt in range(dut_fix_budget):
                result.iterations += 1
                logger.info(
                    f"_fix_simulation_failure: DUT fix attempt "
                    f"{attempt + 1}/{MAX_DUT_FIXES}"
                )

                error_context = (
                    f"COMPILE ERRORS:\n{result.compile_errors}\n\n"
                    f"ASSERTION FAILURES:\n"
                    + "\n".join(result.assertion_failures or ["(none — check sim output)"])
                    + f"\n\nSIM OUTPUT:\n{result.sim_output[:1000]}"
                )

                fixed_dut = self.debug.debug_failure(
                    dut_code=dut_code,
                    testbench_code=result.testbench_code,
                    failing_signal="unknown",
                    error_context=error_context,
                )
                fixed_dut = self._extract_verilog_from_response(fixed_dut)

                if not fixed_dut or not self._is_complete_module(fixed_dut):
                    logger.warning(
                        f"DUT fix attempt {attempt + 1} returned no valid complete module; skipping"
                    )
                    result.error_messages.append(
                        f"DUT fix attempt {attempt + 1}: no valid module returned"
                    )
                    continue

                if fixed_dut.strip() == dut_code.strip():
                    logger.warning(f"DUT fix attempt {attempt + 1} returned unchanged code; skipping")
                    result.error_messages.append(
                        f"DUT fix attempt {attempt + 1}: no change produced"
                    )
                    continue

                dut_code = fixed_dut
                result.dut_code = fixed_dut

                result = self._run_simulation(result)
                if result.passed:
                    logger.info(f"DUT fix attempt {attempt + 1} resolved the failure")
                    return result

                logger.warning(f"DUT fix attempt {attempt + 1} did not resolve the failure")

        # Rollback to original DUT if fixes made things worse (e.g. introduced
        # compile errors that weren't there before).
        if dut_code != original_dut_code:
            logger.info(
                "_fix_simulation_failure: rolling back DUT to original "
                "(fix attempts did not help)"
            )
            dut_code = original_dut_code
            result.dut_code = original_dut_code

        # ── TB regeneration fallback ───────────────────────────────────────
        MAX_TB_FIXES = 6
        logger.info("_fix_simulation_failure: regenerating testbench…")

        current_tb = result.testbench_code
        initial_err = (
            result.compile_errors or
            "\n".join(result.assertion_failures) or
            result.sim_output[:500]
        )
        tb_error_history: list[str] = [f"=== Initial failure ===\n{initial_err}"]

        for tb_attempt in range(MAX_TB_FIXES):
            result.iterations += 1
            cumulative_errors = "\n\n".join(tb_error_history)

            if tb_attempt == 0 and not result.compile_errors:
                # First attempt with assertion failures → regenerate fresh via Ollama
                logger.info("TB regen via Ollama (attempt 1/6)…")
                raw_tb = self.tb_drafter.generate_testbench(
                    dut_code=result.dut_code,
                    specification=specification,
                    module_info=module_info,
                )
            else:
                # Compile errors or subsequent attempts → fix via Gemini
                logger.info(f"TB fix via Gemini (attempt {tb_attempt + 1}/{MAX_TB_FIXES})…")
                raw_tb = self.tb_refiner.fix_testbench(
                    dut_code=result.dut_code,
                    testbench_code=current_tb,
                    error_info=cumulative_errors,
                    module_info=module_info,
                    specification=specification,
                )

            extracted_tb = self._extract_verilog_from_response(raw_tb, prefer_tb=True)
            if not extracted_tb or not self._is_complete_module(extracted_tb):
                logger.warning(
                    f"TB fix attempt {tb_attempt + 1}/{MAX_TB_FIXES}: "
                    f"no valid Verilog returned"
                )
                continue

            tb_valid, tb_err = self._is_valid_tb(extracted_tb, result.dut_code)
            if not tb_valid:
                logger.warning(
                    f"TB fix attempt {tb_attempt + 1}/{MAX_TB_FIXES} "
                    f"failed syntax check: {tb_err[:200]}"
                )
                current_tb = extracted_tb  # keep for next fix attempt
                tb_error_history.append(
                    f"=== Attempt {tb_attempt + 1} syntax errors ===\n{tb_err}"
                )
                continue

            # TB passed syntax check — run simulation
            result.testbench_code = extracted_tb
            result = self._run_simulation(result)
            if result.passed:
                logger.info(
                    f"TB fix attempt {tb_attempt + 1} resolved the failure"
                )
                return result
            logger.warning(
                f"TB fix attempt {tb_attempt + 1} compiled OK "
                f"but simulation still failed"
            )
            current_tb = extracted_tb
            sim_err = (
                result.compile_errors or
                "\n".join(result.assertion_failures) or
                result.sim_output[:500]
            )
            tb_error_history.append(
                f"=== Attempt {tb_attempt + 1} sim failure ===\n{sim_err}"
            )

        logger.warning("All TB fix attempts exhausted")
        return result
