"""
Verilog Tools - Syntax checker, simulator, and AST tracer.

Provides external tools that ReAct agents can use:
- VerilogSyntaxChecker: Validates Verilog syntax using iverilog/verilator
- VerilogSimulator: Simulates Verilog code with testbenches
- ASTWaveformTracer: Traces waveforms back to root cause signals
"""

import logging
import os
import subprocess
import tempfile
from typing import Optional

from verilog_maker.agent.react_engine import Observation

logger = logging.getLogger(__name__)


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
        Perform basic syntax validation without external tools.
        
        Checks for:
        - Module declaration/matching
        - Basic keyword structure
        - Parenthesis/bracket matching
        """
        errors = []
        
        # Check module declaration
        if "module" not in code:
            errors.append("No module declaration found")
        
        # Check for matching endmodule
        module_count = code.count("module")
        endmodule_count = code.count("endmodule")
        if module_count != endmodule_count:
            errors.append(
                f"Mismatched module ({module_count}) and endmodule ({endmodule_count})"
            )
        
        # Check bracket matching
        if code.count("(") != code.count(")"):
            errors.append("Mismatched parentheses")
        if code.count("{") != code.count("}"):
            errors.append("Mismatched braces")
        if code.count("[") != code.count("]"):
            errors.append("Mismatched brackets")
        
        # Check for begin/end balance
        begin_count = code.count("begin")
        end_count = code.count("end")
        if begin_count != end_count:
            errors.append(
                f"Mismatched begin ({begin_count}) and end ({end_count})"
            )
        
        if errors:
            return Observation(
                success=False,
                content="Basic syntax errors:\n" + "\n".join(f"- {e}" for e in errors),
                metadata={"tool": "basic_check"}
            )
        
        return Observation(
            success=True,
            content="Basic syntax check passed (no external tools available)",
            metadata={"tool": "basic_check"}
        )


class VerilogSimulator:
    """
    Simulates Verilog code with testbenches using iverilog.
    
    Generates VCD waveforms and extracts signal values.
    """
    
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
        **kwargs
    ) -> Observation:
        """
        Simulate Verilog DUT with testbench.
        
        Args:
            dut_code: Device under test Verilog code
            testbench_code: Testbench code
            simulation_cycles: Number of cycles to simulate
            
        Returns:
            Observation with simulation results or errors
        """
        if not self.available:
            return Observation(
                success=False,
                content="iverilog not available for simulation"
            )
        
        try:
            os.makedirs(self.work_dir, exist_ok=True)
            
            # Write source files
            dut_file = os.path.join(self.work_dir, "dut.v")
            tb_file = os.path.join(self.work_dir, "tb.v")
            vcd_file = os.path.join(self.work_dir, "output.vcd")
            executable = os.path.join(self.work_dir, "sim_out")
            
            with open(dut_file, 'w') as f:
                f.write(dut_code)
            with open(tb_file, 'w') as f:
                f.write(testbench_code)
            
            # Compile
            compile_result = subprocess.run(
                ["iverilog", "-o", executable, tb_file, dut_file],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if compile_result.returncode != 0:
                return Observation(
                    success=False,
                    content=f"Compilation failed:\n{compile_result.stderr}",
                    metadata={"stage": "compilation"}
                )
            
            # Run simulation
            sim_result = subprocess.run(
                [executable],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=self.work_dir
            )
            
            # Parse VCD if it exists
            waveform_data = ""
            if os.path.exists(vcd_file):
                waveform_data = self._parse_vcd(vcd_file)
            
            if sim_result.returncode == 0:
                return Observation(
                    success=True,
                    content=f"Simulation passed\nOutput: {sim_result.stdout}\n"
                            f"Waveform data: {waveform_data[:500]}",
                    metadata={
                        "stage": "simulation",
                        "cycles": simulation_cycles,
                        "vcd_file": vcd_file
                    }
                )
            else:
                return Observation(
                    success=False,
                    content=f"Simulation failed:\n{sim_result.stderr}\n"
                            f"Output: {sim_result.stdout}",
                    metadata={"stage": "simulation"}
                )
                
        except subprocess.TimeoutExpired:
            return Observation(success=False, content="Simulation timed out")
        except Exception as e:
            return Observation(success=False, content=f"Simulation error: {str(e)}")
    
    def _parse_vcd(self, vcd_file: str) -> str:
        """Parse VCD waveform file and extract signal transitions."""
        signals = {}
        timestamp = 0
        
        try:
            with open(vcd_file, 'r') as f:
                for line in f:
                    line = line.strip()
                    
                    # Parse $var declarations
                    if line.startswith("$var"):
                        parts = line.split()
                        if len(parts) >= 5:
                            signal_name = parts[4].rstrip(";")
                            ref = parts[3]
                            signals[ref] = signal_name
                    
                    # Parse timestamp
                    if line.startswith("#"):
                        timestamp = int(line[1:])
                    
                    # Parse value changes
                    if line and not line.startswith("$"):
                        if len(line) >= 2:
                            value = line[0]
                            ref = line[1:]
                            if ref in signals:
                                pass  # Could build full waveform here
            
            return f"Parsed {len(signals)} signals from VCD"
            
        except Exception as e:
            return f"VCD parse error: {str(e)}"


class ASTWaveformTracer:
    """
    AST-based waveform tracer for debugging Verilog.
    
    Traces signal values backward from failures to root causes.
    Implements the AST-WT approach from VerilogCoder paper.
    """
    
    def execute(
        self,
        code: str,
        failing_signal: str,
        timestamp: int,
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
