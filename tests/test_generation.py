#!/usr/bin/env python
"""
Test script for Verilog code generation.

Runs the generation pipeline against a set of specifications and validates
that every output is syntactically correct Verilog.

Usage:
    source venv/bin/activate
    python test_generation.py [--spec "description"] [--all] [--verbose]

Examples:
    python test_generation.py --spec "Create a 4-bit counter"
    python test_generation.py --all
    python test_generation.py --all --verbose
    python test_generation.py --all --model gemini-2.5-flash
"""

import argparse
import logging
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from verilog_gen.framework import VerilogMaker, GenerationResult, SimulationResult
from verilog_gen.tools.verilog_tools import VerilogSyntaxChecker
from verilog_gen.tools.verilog_checker_py import VerilogSyntaxCheckerPy

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("test_generation")

# Suppress verbose library logging during test runs
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("huggingface_hub").setLevel(logging.WARNING)
logging.getLogger("sentence_transformers").setLevel(logging.WARNING)
logging.getLogger("transformers.modeling_utils").setLevel(logging.ERROR)
logging.getLogger("accelerate").setLevel(logging.WARNING)
logging.getLogger("faiss").setLevel(logging.WARNING)

# ── Timeouts ─────────────────────────────────────────────────────────────────
GENERATION_TIMEOUT = 1800   # seconds per generate() call
SIMULATION_TIMEOUT = 1800   # seconds per simulate() call


def _status(msg: str):
    """Print a status line that stays visible."""
    print(f"\n  >>> {msg}", flush=True)


def _timer_str(seconds: float) -> str:
    """Format seconds as Xm Ys."""
    m, s = divmod(int(seconds), 60)
    return f"{m}m {s}s" if m else f"{s}s"


# ── Test specifications ──────────────────────────────────────────────────────

TEST_SPECS = [
    {
        "name": "4-bit counter",
        "spec": "Create a 4-bit up counter with synchronous reset, enable signal, and overflow output. Use active-low reset (rst_n).",
    },
    {
        "name": "8-bit shift register",
        "spec": "Create an 8-bit serial-in serial-out shift register with enable, synchronous active-low reset.",
    },
    {
        "name": "FIFO buffer",
        "spec": "Create a FIFO buffer with depth 16 and 8-bit data width. Include full and empty flags, synchronous active-low reset.",
    },
    {
        "name": "2-to-1 multiplexer",
        "spec": "Create a 2-to-1 multiplexer with 8-bit inputs and a select signal.",
    },
    {
        "name": "D flip-flop",
        "spec": "Create a parameterized D flip-flop with synchronous active-low reset and enable.",
    },
    {
        "name": "I2C controller",
        "spec": """Create an I2C master controller module with the following interface and behavior:
- Parameters: SCL_CLOCK_DIV (default 250 for 100kHz from 25MHz clock)
- Ports: clk, rst_n (synchronous active-low reset), i2c_scl (inout), i2c_sda (inout), start (input), stop (input), addr (7-bit input), rw (1-bit input for read/write), tx_data (8-bit input), rx_data (8-bit output), done (output), ack (output), error (output for NAK detection)
- Implement standard I2C protocol: start condition, 7-bit address + R/W bit, data transfer with ACK/NAK handling, stop condition
- Use synchronous active-low reset, non-blocking assignments for sequential logic, and parameter-based SCL clock generation""",
    },
    {
        "name": "UART controller",
        "spec": """Create a UART transmitter and receiver module (combined UART controller) with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), BAUD_RATE (default 115_200)
- Ports: clk, rst_n (synchronous active-low reset), uart_tx (output), uart_rx (input), tx_start (input), tx_data (8-bit input), tx_done (output), rx_data (8-bit output), rx_valid (output), rx_error (output for framing/parity error)
- Implement 8-N-1 UART protocol (8 data bits, no parity, 1 stop bit)
- Transmitter: shift out data LSB-first on tx_start, assert tx_done when complete
- Receiver: detect start bit on falling edge of uart_rx, sample at center of each bit, assemble 8 bits, assert rx_valid on stop bit
- Use synchronous active-low reset, non-blocking assignments for sequential logic""",
    },
    {
        "name": "Quad SPI controller",
        "spec": """Create a Quad SPI (QSPI) controller module with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), SPI_CLOCK_DIV (default 4)
- Ports: clk, rst_n (synchronous active-low reset), spi_sck (output), spi_cs_n (output), spi_io (4-bit inout for MOSI/MISO/IO2/IO3), start (input), mode (2-bit input: 00=single, 01=dual, 10=quad), cmd (8-bit input for command byte), addr (24-bit input), tx_data (32-bit input), rx_data (32-bit output), length (5-bit input for data length in bytes), done (output), busy (output)
- Implement SPI modes: single (MOSI/MISO), dual (2-bit IO), quad (4-bit IO)
- Support command phase (8-bit), address phase (24-bit), and data phase (variable length up to 32 bytes)
- Use a state machine (FSM) for protocol sequencing
- Use synchronous active-low reset, non-blocking assignments for sequential logic, and explicit state encoding with localparam""",
    },
]


@dataclass
class TestResult:
    """Result of a single generation + simulation test."""
    name: str
    spec: str
    success: bool = False          # syntax_pass AND simulate_pass (or syntax_pass if skipped)
    syntax_pass: bool = False
    simulate_pass: bool = False
    simulate_skipped: bool = False
    compile_success: bool = False
    verilog: str = ""
    testbench_code: str = ""
    output_file: str = ""
    error: str = ""
    elapsed: float = 0.0
    gen_elapsed: float = 0.0
    sim_elapsed: float = 0.0
    iterations: int = 0            # generation iterations
    sim_iterations: int = 0        # simulation fix iterations
    sim_errors: list = field(default_factory=list)


class VerilogValidator:
    """Validates Verilog code using both pure-Python and iverilog checkers."""

    def __init__(self):
        self.py_checker = VerilogSyntaxCheckerPy()
        self.iverilog_checker = VerilogSyntaxChecker(tool="iverilog")

    def validate(self, code: str) -> dict:
        """
        Validate Verilog code.

        Returns:
            dict with keys: py_pass, iverilog_pass, errors
        """
        result = {"py_pass": False, "iverilog_pass": False, "errors": []}

        # Pure-Python check (always available)
        py_obs = self.py_checker.execute(code)
        result["py_pass"] = py_obs.success
        if not py_obs.success:
            result["errors"].append(f"Pure-Python: {py_obs.content}")

        # iverilog check (if available)
        if self.iverilog_checker.available:
            iv_obs = self.iverilog_checker.execute(code)
            result["iverilog_pass"] = iv_obs.success
            if not iv_obs.success:
                result["errors"].append(f"iverilog: {iv_obs.content}")
        else:
            result["iverilog_pass"] = None  # N/A
            result["errors"].append("iverilog not available for validation")

        return result


def extract_verilog(text: str) -> Optional[str]:
    """Extract Verilog module(s) from text that may contain explanations."""
    pattern = r"(module\s+\w+\s*[\(#]?\s*.*?endmodule)"
    matches = re.findall(pattern, text, re.DOTALL)
    if matches:
        return "\n\n".join(matches)
    return None


def _generate_with_timeout(vm: VerilogMaker, specification: str, timeout: int) -> GenerationResult:
    """Run vm.generate() with a hard timeout using threading."""
    result_container = {"result": None, "error": None}

    def _run():
        try:
            result_container["result"] = vm.generate(specification)
        except Exception as e:
            result_container["error"] = e

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    thread.join(timeout=timeout)

    if thread.is_alive():
        raise TimeoutError(f"Generation exceeded {timeout}s timeout")

    if result_container["error"]:
        raise result_container["error"]

    return result_container["result"]


def _simulate_with_timeout(
    vm: VerilogMaker,
    verilog_file: str,
    specification: str,
    timeout: int,
) -> SimulationResult:
    """Run vm.simulate() with a hard timeout using threading."""
    result_container = {"result": None, "error": None}

    def _run():
        try:
            result_container["result"] = vm.simulate(
                verilog_file=verilog_file,
                specification=specification,
            )
        except Exception as e:
            result_container["error"] = e

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    thread.join(timeout=timeout)

    if thread.is_alive():
        raise TimeoutError(f"Simulation exceeded {timeout}s timeout")

    if result_container["error"]:
        raise result_container["error"]

    return result_container["result"]


def generate_and_validate(
    specification: str,
    model: str = "qwen3.5:9b",
    backend: str = "hybrid",
    ollama_base_url: str = "http://localhost:11434",
    ollama_model: str = "qwen3.5:9b",
    ollama_timeout: int = 600,
    debug_model: str = "gemini-2.5-flash",
    output_dir: str = "output/test_generation",
    max_attempts: int = 5,
    timeout: int = GENERATION_TIMEOUT,
    sim_timeout: int = SIMULATION_TIMEOUT,
    skip_simulate: bool = False,
) -> TestResult:
    """
    Run the full generation + simulation pipeline for one specification.

    Args:
        specification: Natural language description
        model: Primary LLM model name
        backend: 'gemini', 'ollama', or 'hybrid'
        ollama_base_url: Ollama server URL
        ollama_model: Local model for hybrid generation
        debug_model: Gemini model for hybrid debug/reflexion
        output_dir: Where to save output
        max_attempts: Max code generation attempts
        timeout: Max seconds for the generate() call
        sim_timeout: Max seconds for the simulate() call
        skip_simulate: If True, stop after syntax check (no simulation)

    Returns:
        TestResult with pass/fail and diagnostics
    """
    test_name = specification[:40].replace(" ", "_")
    result = TestResult(name=test_name, spec=specification)

    _status(f"Starting: {test_name}")
    start_time = time.time()

    try:
        # Initialize framework
        _status("Loading knowledge base and tools...")
        vm = VerilogMaker(
            model=model,
            backend=backend,
            ollama_base_url=ollama_base_url,
            ollama_model=ollama_model,
            ollama_timeout=ollama_timeout,
            debug_model=debug_model,
            output_dir=output_dir,
            persist_kb=True,
            kb_dir="knowledge_base",
            max_code_attempts=max_attempts,
            max_debug_iterations=5,
            temperature=0.7,
        )

        # Check LLM connection
        if backend == "hybrid":
            backend_label = f"Hybrid (Ollama/{ollama_model} + Gemini/{debug_model})"
        elif backend == "ollama":
            backend_label = f"Ollama ({ollama_base_url})"
        else:
            backend_label = "Gemini API"
        _status(f"Checking {backend_label} connection...")
        if not vm.check_connection():
            result.error = f"Cannot connect to {backend_label}"
            result.elapsed = time.time() - start_time
            return result

        # ── Step 1: Generate ──────────────────────────────────────────────────
        _llm_timeout = ollama_timeout if backend in ("ollama", "hybrid") else timeout
        _status(f"Generating Verilog (LLM timeout: {_timer_str(_llm_timeout)})...")
        gen_start = time.time()
        gen_result: GenerationResult = _generate_with_timeout(vm, specification, timeout)
        result.gen_elapsed = time.time() - gen_start
        result.iterations = gen_result.iterations
        result.output_file = gen_result.output_file
        result.verilog = gen_result.verilog_code

        if not gen_result.verilog_code:
            result.error = "No Verilog code generated"
            result.success = False
            result.elapsed = time.time() - start_time
            return result

        # ── Step 2: Syntax check ─────────────────────────────────────────────
        _status("Validating syntax...")
        validator = VerilogValidator()
        validation = validator.validate(gen_result.verilog_code)
        result.syntax_pass = validation["py_pass"]

        if not result.syntax_pass:
            result.error = "; ".join(validation["errors"])
            result.success = False
            result.elapsed = time.time() - start_time
            _status(f"Syntax FAIL: {test_name} — skipping simulation")
            return result

        # ── Step 3: Simulate ──────────────────────────────────────────────────
        if skip_simulate:
            result.simulate_skipped = True
            result.success = result.syntax_pass
            result.elapsed = time.time() - start_time
            _status(f"Done (syntax only): {test_name} - {'PASS' if result.success else 'FAIL'} ({_timer_str(result.elapsed)})")
            return result

        if not gen_result.output_file:
            result.error = "generate() did not save output file; cannot simulate"
            result.success = False
            result.elapsed = time.time() - start_time
            return result

        _status(f"Simulating (LLM timeout: {_timer_str(_llm_timeout)})...")
        sim_start = time.time()
        sim_result: SimulationResult = _simulate_with_timeout(
            vm, gen_result.output_file, specification, sim_timeout
        )
        result.sim_elapsed = time.time() - sim_start
        result.simulate_pass = sim_result.passed
        result.compile_success = sim_result.compile_success
        result.sim_iterations = sim_result.iterations
        result.sim_errors = sim_result.error_messages
        result.testbench_code = sim_result.testbench_code

        if not result.simulate_pass and not result.error:
            fail_details = (
                sim_result.compile_errors
                or "; ".join(sim_result.assertion_failures)
                or sim_result.sim_output[:200]
                or "simulation did not pass"
            )
            result.error = f"Simulate: {fail_details}"

        result.success = result.syntax_pass and result.simulate_pass
        result.elapsed = time.time() - start_time

        _status(
            f"Done: {test_name} - {'PASS' if result.success else 'FAIL'} "
            f"({_timer_str(result.elapsed)}, "
            f"syntax=PASS, simulate={'PASS' if result.simulate_pass else 'FAIL'})"
        )

    except TimeoutError as e:
        result.error = str(e)
        result.elapsed = time.time() - start_time
        _status(f"TIMEOUT: {test_name} ({_timer_str(result.elapsed)})")

    except Exception as e:
        result.error = str(e)
        result.elapsed = time.time() - start_time
        _status(f"EXCEPTION: {test_name} - {e}")

    if not result.elapsed:
        result.elapsed = time.time() - start_time
    return result


def run_single_test(
    spec_text: str,
    verbose: bool = False,
    model: str = "qwen3.5:9b",
    backend: str = "hybrid",
    ollama_base_url: str = "http://localhost:11434",
    ollama_model: str = "qwen3.5:9b",
    ollama_timeout: int = 600,
    debug_model: str = "gemini-2.5-flash",
    skip_simulate: bool = False,
) -> TestResult:
    """Run a single test with the given specification text."""
    result = generate_and_validate(
        spec_text,
        model=model,
        backend=backend,
        ollama_base_url=ollama_base_url,
        ollama_model=ollama_model,
        ollama_timeout=ollama_timeout,
        debug_model=debug_model,
        skip_simulate=skip_simulate,
    )
    _print_result(result, verbose)
    return result


def run_all_tests(
    verbose: bool = False,
    model: str = "qwen3.5:9b",
    backend: str = "hybrid",
    ollama_base_url: str = "http://localhost:11434",
    ollama_model: str = "qwen3.5:9b",
    ollama_timeout: int = 600,
    debug_model: str = "gemini-2.5-flash",
    skip_simulate: bool = False,
) -> list[TestResult]:
    """Run all predefined test specifications with live progress."""
    results = []
    total_start = time.time()
    total = len(TEST_SPECS)

    if backend == "hybrid":
        mode_str = f"hybrid (ollama/{ollama_model} + gemini/{debug_model})"
    else:
        mode_str = f"backend={backend}, model={model}"
    sim_label = " [syntax only]" if skip_simulate else " [generate + simulate]"
    print(f"\n{'='*70}")
    print(f"Running {total} tests ({mode_str}){sim_label}")
    print(f"{'='*70}")

    for i, spec in enumerate(TEST_SPECS, 1):
        print(f"\n[{i}/{total}] {spec['name']}", flush=True)
        print(f"  Spec: {spec['spec'][:100]}...", flush=True)

        result = generate_and_validate(
            spec["spec"],
            model=model,
            backend=backend,
            ollama_base_url=ollama_base_url,
            ollama_model=ollama_model,
            ollama_timeout=ollama_timeout,
            debug_model=debug_model,
            skip_simulate=skip_simulate,
        )
        results.append(result)

        status = "PASS" if result.success else "FAIL"
        elapsed_str = _timer_str(result.elapsed)
        sim_str = (
            " sim=SKIPPED" if result.simulate_skipped
            else f" sim={'PASS' if result.simulate_pass else 'FAIL'}"
        )
        print(f"  [{status}] {spec['name']} ({elapsed_str}){sim_str}")
        if result.error:
            print(f"  Error: {result.error[:150]}")

    total_elapsed = time.time() - total_start
    _print_summary(results, total_elapsed)
    return results


def _print_result(result: TestResult, verbose: bool = False):
    """Print result of a single test."""
    status = "PASS" if result.success else "FAIL"
    print(f"\n{'='*70}")
    print(f"Test:     {result.name}")
    print(f"Spec:     {result.spec[:120]}")
    print(f"Status:   {status}")
    print(f"Time:     {result.elapsed:.0f}s  (gen={result.gen_elapsed:.0f}s, sim={result.sim_elapsed:.0f}s)")
    print(f"Syntax:   {'PASS' if result.syntax_pass else 'FAIL'}")
    if result.simulate_skipped:
        print(f"Simulate: SKIPPED")
    else:
        print(f"Simulate: {'PASS' if result.simulate_pass else 'FAIL'}  "
              f"(compile={'PASS' if result.compile_success else 'FAIL'}, "
              f"fix_iters={result.sim_iterations})")
    if result.error:
        print(f"Error:    {result.error[:300]}")
    if result.output_file:
        print(f"DUT:      {result.output_file}")

    if verbose and result.verilog:
        print(f"\nGenerated Verilog ({len(result.verilog)} chars):")
        print("-" * 70)
        print(result.verilog)
        print("-" * 70)

    if verbose and result.testbench_code:
        print(f"\nGenerated Testbench ({len(result.testbench_code)} chars):")
        print("-" * 70)
        print(result.testbench_code)
        print("-" * 70)


def _print_summary(results: list[TestResult], total_elapsed: float = 0):
    """Print test summary."""
    print(f"\n{'='*70}")
    print("SUMMARY")
    print(f"{'='*70}")

    total = len(results)
    passed = sum(1 for r in results if r.success)
    failed = total - passed
    syntax_passed = sum(1 for r in results if r.syntax_pass)
    sim_ran = [r for r in results if not r.simulate_skipped]
    sim_passed = sum(1 for r in sim_ran if r.simulate_pass)

    print(f"Total:          {total}")
    print(f"Passed (full):  {passed}/{total}")
    print(f"Syntax pass:    {syntax_passed}/{total}")
    if sim_ran:
        print(f"Simulate pass:  {sim_passed}/{len(sim_ran)}")
    else:
        print(f"Simulate pass:  N/A (skipped)")

    if failed > 0:
        print(f"\nFailed tests:")
        for r in results:
            if not r.success:
                stage = "syntax" if not r.syntax_pass else ("sim" if not r.simulate_pass else "?")
                print(f"  - [{stage}] {r.name}: {r.error[:100]}")

    if total_elapsed > 0:
        print(f"\nTotal time: {_timer_str(total_elapsed)}")

    print(f"\nDetails:")
    for r in results:
        status = "PASS" if r.success else "FAIL"
        sim_col = "skip" if r.simulate_skipped else ("sim=PASS" if r.simulate_pass else "sim=FAIL")
        print(f"  [{status}] {r.name} ({_timer_str(r.elapsed)}) syntax={'PASS' if r.syntax_pass else 'FAIL'} {sim_col}")


def save_report(results: list[TestResult], output_path: str = "test_report.txt"):
    """Save test report to file."""
    with open(output_path, "w") as f:
        f.write("VerilogMaker Generation + Simulation Test Report\n")
        f.write("=" * 60 + "\n\n")

        for r in results:
            f.write(f"Test:             {r.name}\n")
            f.write(f"Spec:             {r.spec}\n")
            f.write(f"Status:           {'PASS' if r.success else 'FAIL'}\n")
            f.write(f"Time total:       {r.elapsed:.0f}s  (gen={r.gen_elapsed:.0f}s, sim={r.sim_elapsed:.0f}s)\n")
            f.write(f"Gen iterations:   {r.iterations}\n")
            f.write(f"Syntax:           {'PASS' if r.syntax_pass else 'FAIL'}\n")
            if r.simulate_skipped:
                f.write(f"Simulate:         SKIPPED\n")
            else:
                f.write(f"Simulate:         {'PASS' if r.simulate_pass else 'FAIL'}\n")
                f.write(f"Compile:          {'PASS' if r.compile_success else 'FAIL'}\n")
                f.write(f"Sim fix iters:    {r.sim_iterations}\n")
                if r.sim_errors:
                    f.write(f"Sim errors:       {'; '.join(r.sim_errors[:3])}\n")
            if r.error:
                f.write(f"Error:            {r.error}\n")
            if r.output_file:
                f.write(f"DUT file:         {r.output_file}\n")
            f.write("\n")

            if r.verilog:
                f.write("Generated Verilog:\n")
                f.write("-" * 40 + "\n")
                f.write(r.verilog)
                f.write("\n" + "-" * 40 + "\n\n")

            if r.testbench_code:
                f.write("Generated Testbench:\n")
                f.write("-" * 40 + "\n")
                f.write(r.testbench_code)
                f.write("\n" + "-" * 40 + "\n\n")

        passed = sum(1 for r in results if r.success)
        syntax_passed = sum(1 for r in results if r.syntax_pass)
        sim_ran = [r for r in results if not r.simulate_skipped]
        sim_passed = sum(1 for r in sim_ran if r.simulate_pass)
        f.write(f"\nSummary: {passed}/{len(results)} passed")
        f.write(f" | syntax: {syntax_passed}/{len(results)}")
        if sim_ran:
            f.write(f" | simulate: {sim_passed}/{len(sim_ran)}")
        f.write("\n")


def main():
    """Parse arguments and run tests."""
    parser = argparse.ArgumentParser(description="Test Verilog generation pipeline")
    parser.add_argument(
        "--spec",
        type=str,
        help="Run a single test with this specification",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run all predefined tests",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Show generated Verilog code",
    )
    parser.add_argument(
        "--backend",
        "-b",
        type=str,
        default=os.getenv("VERILOG_BACKEND", "hybrid"),
        choices=["gemini", "ollama", "hybrid"],
        help="LLM backend: gemini, ollama, or hybrid (local generate + online debug). Default: hybrid",
    )
    parser.add_argument(
        "--model",
        "-m",
        type=str,
        default=None,
        help="Model name (default: gemini-2.5-flash for gemini, qwen3.5:9b for ollama)",
    )
    parser.add_argument(
        "--ollama-url",
        type=str,
        default=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        help="Ollama server URL (default: http://localhost:11434)",
    )
    parser.add_argument(
        "--ollama-model",
        type=str,
        default=os.getenv("OLLAMA_MODEL", "qwen3.5:9b"),
        choices=["qwen3.5:9b", "gemma4:e4b"],
        help="Ollama model for local/hybrid generation (default: qwen3.5:9b)",
    )
    parser.add_argument(
        "--debug-model",
        type=str,
        default=os.getenv("DEBUG_MODEL", "gemini-2.5-flash"),
        help="Gemini model for hybrid debug/reflexion (default: gemini-2.5-flash)",
    )
    parser.add_argument(
        "--ollama-timeout",
        type=int,
        default=int(os.getenv("OLLAMA_TIMEOUT", "600")),
        help="Seconds to wait for each Ollama request (default: 600)",
    )
    parser.add_argument(
        "--skip-simulate",
        action="store_true",
        help="Skip simulation step — validate syntax only (faster)",
    )
    parser.add_argument(
        "--report",
        type=str,
        default="test_report.txt",
        help="Save report to this file",
    )
    args = parser.parse_args()

    if not args.spec and not args.all:
        parser.print_help()
        print("\nError: Specify --spec or --all")
        sys.exit(1)

    # Resolve default model based on backend
    model = args.model
    if model is None:
        if args.backend == "gemini":
            model = "gemini-2.5-flash"
        elif args.backend == "ollama":
            model = args.ollama_model
        else:  # hybrid
            model = args.ollama_model  # primary model label

    # Run tests
    if args.spec:
        results = [run_single_test(
            args.spec,
            verbose=args.verbose,
            model=model,
            backend=args.backend,
            ollama_base_url=args.ollama_url,
            ollama_model=args.ollama_model,
            ollama_timeout=args.ollama_timeout,
            debug_model=args.debug_model,
            skip_simulate=args.skip_simulate,
        )]
    else:
        results = run_all_tests(
            verbose=args.verbose,
            model=model,
            backend=args.backend,
            ollama_base_url=args.ollama_url,
            ollama_model=args.ollama_model,
            ollama_timeout=args.ollama_timeout,
            debug_model=args.debug_model,
            skip_simulate=args.skip_simulate,
        )

    # Save report
    save_report(results, args.report)
    print(f"\nReport saved to: {args.report}")

    # Exit with appropriate code
    passed = sum(1 for r in results if r.success)
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
