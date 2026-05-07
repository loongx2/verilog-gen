"""
Verilog Tools - Syntax checker, simulator, and AST tracer.

Provides external tools that ReAct agents can use:
- VerilogSyntaxChecker: Validates Verilog syntax using iverilog/verilator
  or falls back to the pure-Python checker (VerilogSyntaxCheckerPy)
- VerilogSimulator: Simulates Verilog code with testbenches
- ASTWaveformTracer: Traces waveforms back to root cause signals
"""

import logging
import os
import subprocess
import tempfile
from typing import Optional

from verilog_gen.agent.react_engine import Observation

logger = logging.getLogger(__name__)

from verilog_gen.tools.verilog_checker_py import VerilogSyntaxCheckerPy


class VerilogSyntaxChecker:
    """
    Checks Verilog syntax using iverilog or verilator.
    
    Falls back gracefully if tools are not installed.
    """
    
    def __init__(self, tool: str = "iverilog"):
        self.tool = tool
        self._check_availability()
    
    def _check_availability(self):
        """Check if the syntax checking tool is available."""
        if self.tool == "iverilog":
            self.available = self._check_command("iverilog")
        elif self.tool == "verilator":
            self.available = self._check_command("verilator")
        else:
            self.available = False
            logger.warning(f"Unknown syntax checker tool: {self.tool}")
    
    @staticmethod
    def _check_command(cmd: str) -> bool:
        try:
            subprocess.run(
                [cmd, "--version"],
                capture_output=True,
                timeout=10
            )
            return True
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False
    
    def execute(self, code: str, **kwargs) -> Observation:
        """
        Check Verilog syntax.
        
        Args:
            code: Verilog source code to check
            
        Returns:
            Observation with success status and any error messages
        """
        if not self.available:
            return self._basic_syntax_check(code)
        
        if self.tool == "iverilog":
            return self._check_with_iverilog(code)
        elif self.tool == "verilator":
            return self._check_with_verilator(code)
        
        return Observation(success=False, content="No syntax checker available")
    
    def _check_with_iverilog(self, code: str) -> Observation:
        """Check syntax using Icarus Verilog."""
        try:
            with tempfile.NamedTemporaryFile(
                mode='w', suffix='.v', delete=False
            ) as f:
                f.write(code)
                temp_file = f.name
            
            result = subprocess.run(
                ["iverilog", "-t", "null", temp_file],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            os.unlink(temp_file)
            
            if result.returncode == 0:
                return Observation(
                    success=True,
                    content="Syntax check passed",
                    metadata={"tool": "iverilog", "warnings": result.stderr.strip()}
                )
            else:
                return Observation(
                    success=False,
                    content=f"Syntax errors:\n{result.stderr}",
                    metadata={"tool": "iverilog"}
                )
                
        except subprocess.TimeoutExpired:
            return Observation(success=False, content="Syntax check timed out")
        except Exception as e:
            return Observation(success=False, content=f"Error: {str(e)}")
    
    def _check_with_verilator(self, code: str) -> Observation:
        """Check syntax using Verilator."""
        try:
            with tempfile.NamedTemporaryFile(
                mode='w', suffix='.v', delete=False
            ) as f:
                f.write(code)
                temp_file = f.name
            
            result = subprocess.run(
                [
                    "verilator",
                    "--lint-only",
                    "-Wno-lint",
                    temp_file
                ],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            os.unlink(temp_file)
            
            if result.returncode == 0:
                return Observation(
                    success=True,
                    content="Lint check passed",
                    metadata={"tool": "verilator"}
                )
            else:
                return Observation(
                    success=False,
                    content=f"Lint errors:\n{result.stderr}",
                    metadata={"tool": "verilator"}
                )
                
        except subprocess.TimeoutExpired:
            return Observation(success=False, content="Lint check timed out")
        except Exception as e:
            return Observation(success=False, content=f"Error: {str(e)}")
    
    def _basic_syntax_check(self, code: str) -> Observation:
        """
        Pure-Python Verilog syntax checker (no external tools needed).

        Checks:
        - Balanced delimiters: ( ) [ ] { } begin/end module/endmodule
        - Module structure and port declarations
        - Statement-level parsing (always, assign, wire, reg, etc.)
        - Blocking vs non-blocking assignment warnings
        - Reset presence warning
        """
        py_checker = VerilogSyntaxCheckerPy()
        return py_checker.execute(code)


class VerilogSimulator:
    """
    Simulates Verilog code with testbenches using iverilog/vvp.

    Structured error reporting separates compile-phase errors from
    runtime assertion failures, with a hard timeout on the simulation
    process to handle testbenches that forget ``$finish``.
    """

    #: Timeout (seconds) for the compile step (iverilog)
    COMPILE_TIMEOUT = 30
    #: Timeout (seconds) for the simulation step (vvp). Catches missing $finish.
    SIM_TIMEOUT = 60

    def __init__(self, work_dir: Optional[str] = None):
        self.work_dir = work_dir or tempfile.mkdtemp(prefix="verilog_sim_")
        self.available = self._check_iverilog()

    @staticmethod
    def _check_iverilog() -> bool:
        try:
            subprocess.run(
                ["iverilog", "--version"],
                capture_output=True,
                timeout=10
            )
            return True
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    def execute(
        self,
        dut_code: str,
        testbench_code: str,
        simulation_cycles: int = 100,
        aux_files: Optional[dict] = None,
        **kwargs
    ) -> Observation:
        """
        Simulate Verilog DUT with testbench.

        Args:
            dut_code: Verilog source for the DUT module.
            testbench_code: Verilog source for the testbench module.
            simulation_cycles: Ignored (kept for API compatibility).
            aux_files: Optional ``{filename: content}`` dict of extra Verilog
                sources (e.g. BFM include files) written to ``work_dir`` and
                appended to the ``iverilog`` compile command.

        Returns an ``Observation`` whose ``metadata`` contains:

        ``compile_success`` (bool)
            Whether ``iverilog`` compiled the sources without errors.
        ``sim_success`` (bool)
            Whether ``vvp`` exited cleanly (return-code 0) within the timeout.
        ``assertion_failures`` (list[str])
            Lines from simulation stdout that start with ``FAIL:``.
        ``vcd_file`` (str | None)
            Absolute path to the generated VCD, or ``None`` if absent.
        ``sim_output`` (str)
            Full stdout captured from the simulation run.
        ``compile_errors`` (str)
            Stderr from the compile step when ``compile_success`` is False.
        """
        if not self.available:
            return Observation(
                success=False,
                content="iverilog not available for simulation",
                metadata={
                    "compile_success": False,
                    "sim_success": False,
                    "assertion_failures": [],
                    "vcd_file": None,
                    "sim_output": "",
                    "compile_errors": "iverilog not installed",
                },
            )

        try:
            os.makedirs(self.work_dir, exist_ok=True)

            dut_file = os.path.join(self.work_dir, "dut.v")
            tb_file = os.path.join(self.work_dir, "tb.v")
            vcd_file = os.path.join(self.work_dir, "output.vcd")
            executable = os.path.join(self.work_dir, "sim_out")

            with open(dut_file, "w") as f:
                f.write(dut_code)
            with open(tb_file, "w") as f:
                f.write(testbench_code)

            # ── Write auxiliary files (BFMs, includes, etc.) ──────────────
            aux_paths = []
            for fname, content in (aux_files or {}).items():
                aux_path = os.path.join(self.work_dir, fname)
                with open(aux_path, "w") as f:
                    f.write(content)
                aux_paths.append(aux_path)

            # ── Phase 1: Compile ──────────────────────────────────────────
            compile_result = subprocess.run(
                ["iverilog", "-o", executable, tb_file, dut_file] + aux_paths,
                capture_output=True,
                text=True,
                timeout=self.COMPILE_TIMEOUT,
            )

            compile_success = compile_result.returncode == 0
            if not compile_success:
                return Observation(
                    success=False,
                    content=f"Compilation failed:\n{compile_result.stderr}",
                    metadata={
                        "compile_success": False,
                        "sim_success": False,
                        "assertion_failures": [],
                        "vcd_file": None,
                        "sim_output": "",
                        "compile_errors": compile_result.stderr,
                    },
                )

            # ── Phase 2: Simulate ─────────────────────────────────────────
            timed_out = False
            try:
                sim_result = subprocess.run(
                    [executable],
                    capture_output=True,
                    text=True,
                    timeout=self.SIM_TIMEOUT,
                    cwd=self.work_dir,
                )
                sim_stdout = sim_result.stdout
                sim_returncode = sim_result.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                sim_stdout = ""
                sim_returncode = -1

            # ── Parse assertion failures ──────────────────────────────────
            assertion_failures = [
                line.strip()
                for line in sim_stdout.splitlines()
                if line.strip().startswith("FAIL:")
            ]

            # ── Parse VCD ────────────────────────────────────────────────
            vcd_summary = self._parse_vcd(vcd_file)
            vcd_path = vcd_file if os.path.exists(vcd_file) else None

            sim_success = (
                not timed_out
                and sim_returncode == 0
                and not assertion_failures
            )

            if timed_out:
                content = (
                    f"Simulation timed out after {self.SIM_TIMEOUT}s "
                    "(missing $finish or infinite loop)"
                )
            elif not sim_success:
                failures_text = (
                    "\n".join(assertion_failures)
                    if assertion_failures
                    else "(no explicit FAIL: lines; check sim output)"
                )
                content = (
                    f"Simulation failed — assertion failures:\n{failures_text}\n"
                    f"Full output:\n{sim_stdout}"
                )
            else:
                content = (
                    f"Simulation passed\n"
                    f"Output: {sim_stdout}\n"
                    f"Waveform: {vcd_summary}"
                )

            return Observation(
                success=sim_success,
                content=content,
                metadata={
                    "compile_success": compile_success,
                    "sim_success": sim_success,
                    "assertion_failures": assertion_failures,
                    "vcd_file": vcd_path,
                    "sim_output": sim_stdout,
                    "compile_errors": "",
                    "timed_out": timed_out,
                },
            )

        except subprocess.TimeoutExpired:
            return Observation(
                success=False,
                content="Compile step timed out",
                metadata={
                    "compile_success": False,
                    "sim_success": False,
                    "assertion_failures": [],
                    "vcd_file": None,
                    "sim_output": "",
                    "compile_errors": "compile timed out",
                },
            )
        except Exception as e:
            logger.exception("VerilogSimulator.execute() raised an exception")
            return Observation(
                success=False,
                content=f"Simulation error: {e}",
                metadata={
                    "compile_success": False,
                    "sim_success": False,
                    "assertion_failures": [],
                    "vcd_file": None,
                    "sim_output": "",
                    "compile_errors": str(e),
                },
            )

    def _parse_vcd(self, vcd_file: str) -> str:
        """Parse VCD waveform file and count declared signals.

        Returns a short summary string.  Handles a missing or empty VCD
        file gracefully without raising.
        """
        if not os.path.exists(vcd_file):
            return "No VCD file generated"

        signals: dict[str, str] = {}
        try:
            with open(vcd_file, "r") as f:
                for line in f:
                    line = line.strip()
                    # $var wire 1 ! clk $end  →  ref="!", name="clk"
                    if line.startswith("$var"):
                        parts = line.split()
                        if len(parts) >= 5:
                            ref = parts[3]
                            signal_name = parts[4].rstrip(";")
                            signals[ref] = signal_name
            return f"VCD: {len(signals)} signal(s) recorded"
        except Exception as e:
            logger.debug("VCD parse warning: %s", e)
            return f"VCD present but could not be fully parsed: {e}"


class ASTWaveformTracer:
    """
    AST-based waveform tracer for debugging Verilog.
    
    Traces signal values backward from failures to root causes.
    Implements the AST-WT approach from VerilogCoder paper.
    """
    
    def execute(
        self,
        code: str = "",
        failing_signal: str = "unknown",
        timestamp: int = 0,
        **kwargs
    ) -> Observation:
        """
        Trace a failing signal back to its root cause.
        
        Args:
            code: Verilog source code
            failing_signal: Name of the signal that failed
            timestamp: Simulation timestamp where failure occurred
            
        Returns:
            Observation with traced signal dependencies
        """
        try:
            # Parse the code to find signal dependencies
            dependencies = self._extract_dependencies(code, failing_signal)
            
            if dependencies:
                return Observation(
                    success=True,
                    content=f"Traced dependencies for '{failing_signal}' "
                            f"at t={timestamp}:\n" +
                            "\n".join(f"  - {d}" for d in dependencies),
                    metadata={
                        "tool": "ast_waveform_tracer",
                        "failing_signal": failing_signal,
                        "timestamp": timestamp,
                        "dependencies": dependencies
                    }
                )
            else:
                return Observation(
                    success=False,
                    content=f"Could not trace dependencies for '{failing_signal}'"
                )
                
        except Exception as e:
            return Observation(
                success=False,
                content=f"AST tracing error: {str(e)}"
            )
    
    def _extract_dependencies(self, code: str, signal: str) -> list[str]:
        """
        Extract signal dependencies from Verilog code.
        
        Performs simplified AST analysis:
        1. Find assignments to the target signal
        2. Extract right-hand side expressions
        3. Identify dependent signals
        """
        dependencies = set()
        lines = code.split("\n")
        
        for line in lines:
            line = line.strip()
            
            # Skip comments and empty lines
            if line.startswith("//") or not line:
                continue
            
            # Check if this line assigns to our signal
            if signal in line and ("<=" in line or ("=" in line and "==" not in line)):
                # Extract RHS (simplified)
                if "<=" in line:
                    rhs = line.split("<=")[1]
                else:
                    rhs = line.split("=")[1]
                
                # Extract signal names from RHS
                tokens = rhs.replace("(", " ").replace(")", " ").replace(",", " ").split()
                for token in tokens:
                    token = token.strip()
                    # Skip constants, operators, and keywords
                    if (token and not token.isdigit() and 
                        token not in ["1", "0", "1'b0", "1'b1", "+", "-", "&", "|", "^"] and
                        not token.startswith("'") and
                        token not in ["begin", "end", "if", "else", "case"]):
                        dependencies.add(token)
        
        return list(dependencies)


class VerilogKnowledgeRetriever:
    """
    Tool for retrieving relevant Verilog knowledge.
    
    Queries the vector database for code patterns, specs, and conventions.
    """
    
    def __init__(self, knowledge_base):
        self.kb = knowledge_base
    
    def execute(
        self,
        query: str,
        categories: Optional[list[str]] = None,
        k: int = 5,
        **kwargs
    ) -> Observation:
        """
        Retrieve relevant Verilog knowledge.
        
        Args:
            query: Search query
            categories: Optional list of categories to search
            k: Number of results
            
        Returns:
            Observation with retrieved knowledge
        """
        try:
            if categories:
                results = self.kb.search_by_category(query, categories, k)
            else:
                results = self.kb.search(query, k)
            
            if results:
                content = "Retrieved knowledge:\n"
                for i, r in enumerate(results, 1):
                    content += f"\n[{i}] ({r['category']}) [score: {r['score']:.3f}]\n{r['text']}\n"
                
                return Observation(
                    success=True,
                    content=content,
                    metadata={
                        "tool": "knowledge_retriever",
                        "results_count": len(results),
                        "results": results
                    }
                )
            else:
                return Observation(
                    success=False,
                    content="No relevant knowledge found for query"
                )
                
        except Exception as e:
            return Observation(
                success=False,
                content=f"Knowledge retrieval error: {str(e)}"
            )
