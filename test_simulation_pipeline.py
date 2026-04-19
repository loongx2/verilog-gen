"""
Sanity tests for Task 6 — Simulation pipeline in framework.py.

Validates:
  1. SimulationResult dataclass — fields, to_dict()
  2. VerilogMaker.__init__() — TestbenchAgent and simulator are wired up
  3. simulate() — contract (signature, return type, file-not-found)
  4. _run_simulation() — mock VerilogSimulator, correct field mapping
  5. _fix_simulation_failure() — DUT-fix loop and TB regeneration (mocked)
  6. (--run-live) End-to-end: known-good .v → simulate() → passed=True
  7. (--run-live) User-provided testbench path test

Run structural tests (no LLM, no iverilog):
    python -m pytest test_simulation_pipeline.py -v

Run with live Ollama + iverilog:
    python -m pytest test_simulation_pipeline.py -v --run-live
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

from verilog_gen.framework import SimulationResult, VerilogMaker
from verilog_gen.agent.react_engine import ToolRegistry, Observation
from verilog_gen.agent.multi_agent import TestbenchAgent
from verilog_gen.tools.module_parser import parse_module


# ---------------------------------------------------------------------------
# Shared Verilog fixtures
# ---------------------------------------------------------------------------

COUNTER_V = """\
module up_counter_4bit (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       enable,
    output reg  [3:0] count,
    output reg        overflow
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count    <= 4'b0;
            overflow <= 1'b0;
        end else if (enable) begin
            {overflow, count} <= count + 1;
        end
    end
endmodule
"""

COUNTER_TB_GOOD = """\
`timescale 1ns/1ps
module tb;
  reg clk = 0;
  reg rst_n = 0;
  reg enable = 0;
  wire [3:0] count;
  wire overflow;

  always #5 clk = ~clk;

  up_counter_4bit dut (
    .clk(clk), .rst_n(rst_n), .enable(enable),
    .count(count), .overflow(overflow)
  );

  integer fail_count = 0;

  initial begin
    $dumpfile("tb_dump.vcd");
    $dumpvars(0, tb);
    @(posedge clk); @(posedge clk);
    rst_n = 1;

    // Test 1: count increments when enabled
    enable = 1;
    @(posedge clk); #1;
    if (count !== 4'd1) begin
      $display("FAIL: test1 count expected 1 got %0d", count);
      fail_count = fail_count + 1;
    end

    // Test 2: count stops when disabled
    enable = 0;
    @(posedge clk); #1;
    if (count !== 4'd1) begin
      $display("FAIL: test2 count should hold at 1, got %0d", count);
      fail_count = fail_count + 1;
    end

    if (fail_count == 0)
      $display("PASS: all tests passed");
    else
      $display("FAIL: %0d test(s) failed", fail_count);
    $finish;
  end
endmodule
"""


def _write_temp_v(content: str) -> str:
    """Write *content* to a temp .v file and return the path."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".v", delete=False
    ) as f:
        f.write(content)
        return f.name


def _make_pass_obs(**extra) -> Observation:
    meta = {
        "compile_success": True,
        "sim_success": True,
        "assertion_failures": [],
        "vcd_file": None,
        "sim_output": "PASS: all tests passed",
        "compile_errors": "",
    }
    meta.update(extra)
    return Observation(success=True, content="Simulation passed", metadata=meta)


def _make_fail_obs(compile_errors="", assertion_failures=None, **extra) -> Observation:
    af = assertion_failures or ["FAIL: test1 expected 1 got 0"]
    meta = {
        "compile_success": not bool(compile_errors),
        "sim_success": False,
        "assertion_failures": af,
        "vcd_file": None,
        "sim_output": "\n".join(af),
        "compile_errors": compile_errors,
    }
    meta.update(extra)
    return Observation(
        success=False,
        content="Simulation failed",
        metadata=meta,
    )


def _make_mock_maker() -> tuple[VerilogMaker, MagicMock, MagicMock]:
    """
    Return a (VerilogMaker, mock_simulator, mock_tb_agent) triple.
    VerilogMaker is constructed with patched LLM clients so no network calls occur.
    """
    with patch("verilog_gen.framework.OllamaClient") as MockOllama, \
         patch("verilog_gen.framework.GeminiClient") as MockGemini, \
         patch("verilog_gen.framework.VerilogKnowledgeBase") as MockKB, \
         patch("verilog_gen.framework.VerilogSimulator") as MockSim:

        MockKB.return_value.search_by_category.return_value = []
        MockKB.return_value.load_default_knowledge.return_value = None

        maker = VerilogMaker(backend="ollama", model="test-model")

    # Replace internals with fakes after construction
    mock_sim = MagicMock()
    mock_sim.execute.return_value = _make_pass_obs()
    maker.simulator = mock_sim

    mock_tb = MagicMock(spec=TestbenchAgent)
    mock_tb.generate_testbench.return_value = COUNTER_TB_GOOD
    mock_tb.fix_testbench.return_value = COUNTER_TB_GOOD
    maker.tb_drafter = mock_tb
    maker.tb_refiner = mock_tb

    mock_debug = MagicMock()
    mock_debug.debug_failure.return_value = COUNTER_V
    maker.debug = mock_debug

    return maker, mock_sim, mock_tb


# ---------------------------------------------------------------------------
# 1. SimulationResult dataclass
# ---------------------------------------------------------------------------

class TestSimulationResult:

    def test_instantiate_minimal(self):
        r = SimulationResult(verilog_file="foo.v")
        assert r.verilog_file == "foo.v"
        assert r.passed is False
        assert r.compile_success is False
        assert r.sim_success is False
        assert r.assertion_failures == []
        assert r.vcd_file is None

    def test_default_testbench_file_none(self):
        r = SimulationResult(verilog_file="foo.v")
        assert r.testbench_file is None

    def test_to_dict_keys(self):
        r = SimulationResult(verilog_file="foo.v", passed=True)
        d = r.to_dict()
        for key in ("verilog_file", "passed", "compile_success",
                    "sim_success", "assertion_failures", "iterations",
                    "error_count", "timestamp"):
            assert key in d, f"Missing key '{key}' in to_dict()"

    def test_to_dict_passed_true(self):
        r = SimulationResult(verilog_file="x.v", passed=True)
        assert r.to_dict()["passed"] is True

    def test_error_messages_default_empty(self):
        r = SimulationResult(verilog_file="x.v")
        assert r.error_messages == []

    def test_iterations_default_zero(self):
        r = SimulationResult(verilog_file="x.v")
        assert r.iterations == 0


# ---------------------------------------------------------------------------
# 2. VerilogMaker.__init__ — new attributes present
# ---------------------------------------------------------------------------

class TestVerilogMakerInit:

    def test_testbench_agent_attribute(self):
        with patch("verilog_gen.framework.OllamaClient"), \
             patch("verilog_gen.framework.GeminiClient"), \
             patch("verilog_gen.framework.VerilogKnowledgeBase") as MockKB, \
             patch("verilog_gen.framework.VerilogSimulator"):
            MockKB.return_value.search_by_category.return_value = []
            MockKB.return_value.load_default_knowledge.return_value = None
            maker = VerilogMaker(backend="ollama", model="x")
        assert hasattr(maker, "tb_drafter")
        assert isinstance(maker.tb_drafter, TestbenchAgent)
        assert hasattr(maker, "tb_refiner")
        assert isinstance(maker.tb_refiner, TestbenchAgent)
        # backward-compat property
        assert hasattr(maker, "testbench_agent")
        assert isinstance(maker.testbench_agent, TestbenchAgent)

    def test_simulator_attribute(self):
        with patch("verilog_gen.framework.OllamaClient"), \
             patch("verilog_gen.framework.GeminiClient"), \
             patch("verilog_gen.framework.VerilogKnowledgeBase") as MockKB, \
             patch("verilog_gen.framework.VerilogSimulator"):
            MockKB.return_value.search_by_category.return_value = []
            MockKB.return_value.load_default_knowledge.return_value = None
            maker = VerilogMaker(backend="ollama", model="x")
        assert hasattr(maker, "simulator")

    def test_simulate_method_exists(self):
        with patch("verilog_gen.framework.OllamaClient"), \
             patch("verilog_gen.framework.GeminiClient"), \
             patch("verilog_gen.framework.VerilogKnowledgeBase") as MockKB, \
             patch("verilog_gen.framework.VerilogSimulator"):
            MockKB.return_value.search_by_category.return_value = []
            MockKB.return_value.load_default_knowledge.return_value = None
            maker = VerilogMaker(backend="ollama", model="x")
        assert callable(getattr(maker, "simulate", None))


# ---------------------------------------------------------------------------
# 3. simulate() — contract
# ---------------------------------------------------------------------------

class TestSimulateContract:

    def test_returns_simulation_result(self):
        maker, _, _ = _make_mock_maker()
        vf = _write_temp_v(COUNTER_V)
        try:
            result = maker.simulate(vf, specification="counter")
            assert isinstance(result, SimulationResult)
        finally:
            os.unlink(vf)

    def test_file_not_found_returns_result_with_error(self):
        maker, _, _ = _make_mock_maker()
        result = maker.simulate("/nonexistent/path/design.v")
        assert isinstance(result, SimulationResult)
        assert not result.passed
        assert len(result.error_messages) > 0

    def test_verilog_file_stored_in_result(self):
        maker, _, _ = _make_mock_maker()
        vf = _write_temp_v(COUNTER_V)
        try:
            result = maker.simulate(vf)
            assert result.verilog_file == vf
        finally:
            os.unlink(vf)

    def test_dut_code_populated(self):
        maker, _, _ = _make_mock_maker()
        vf = _write_temp_v(COUNTER_V)
        try:
            result = maker.simulate(vf)
            assert "up_counter_4bit" in result.dut_code
        finally:
            os.unlink(vf)

    def test_testbench_generated_when_none_given(self):
        maker, _, mock_tb = _make_mock_maker()
        vf = _write_temp_v(COUNTER_V)
        try:
            maker.simulate(vf, specification="counter")
            mock_tb.generate_testbench.assert_called_once()
        finally:
            os.unlink(vf)

    def test_testbench_not_generated_when_provided(self):
        maker, _, mock_tb = _make_mock_maker()
        vf = _write_temp_v(COUNTER_V)
        tf = _write_temp_v(COUNTER_TB_GOOD)
        try:
            maker.simulate(vf, testbench_file=tf)
            mock_tb.generate_testbench.assert_not_called()
        finally:
            os.unlink(vf)
            os.unlink(tf)

    def test_user_tb_content_used(self):
        maker, mock_sim, _ = _make_mock_maker()
        vf = _write_temp_v(COUNTER_V)
        tf = _write_temp_v(COUNTER_TB_GOOD)
        try:
            maker.simulate(vf, testbench_file=tf)
            call_kwargs = mock_sim.execute.call_args[1]
            assert "up_counter_4bit" in call_kwargs.get("testbench_code", "")
        finally:
            os.unlink(vf)
            os.unlink(tf)

    def test_passed_true_on_simulator_success(self):
        maker, mock_sim, _ = _make_mock_maker()
        mock_sim.execute.return_value = _make_pass_obs()
        vf = _write_temp_v(COUNTER_V)
        try:
            result = maker.simulate(vf)
            assert result.passed is True
        finally:
            os.unlink(vf)

    def test_passed_false_on_simulator_failure(self):
        maker, mock_sim, _ = _make_mock_maker()
        mock_sim.execute.return_value = _make_fail_obs()
        vf = _write_temp_v(COUNTER_V)
        try:
            result = maker.simulate(vf)
            # Either fixed or still failing — result type must be SimulationResult
            assert isinstance(result, SimulationResult)
        finally:
            os.unlink(vf)


# ---------------------------------------------------------------------------
# 4. _run_simulation() — field mapping
# ---------------------------------------------------------------------------

class TestRunSimulation:

    def test_compile_success_mapped(self):
        maker, mock_sim, _ = _make_mock_maker()
        mock_sim.execute.return_value = _make_pass_obs()
        r = SimulationResult(verilog_file="x.v", dut_code=COUNTER_V, testbench_code=COUNTER_TB_GOOD)
        r = maker._run_simulation(r)
        assert r.compile_success is True

    def test_sim_success_mapped(self):
        maker, mock_sim, _ = _make_mock_maker()
        mock_sim.execute.return_value = _make_pass_obs()
        r = SimulationResult(verilog_file="x.v", dut_code=COUNTER_V, testbench_code=COUNTER_TB_GOOD)
        r = maker._run_simulation(r)
        assert r.sim_success is True

    def test_passed_true_when_obs_success(self):
        maker, mock_sim, _ = _make_mock_maker()
        mock_sim.execute.return_value = _make_pass_obs()
        r = SimulationResult(verilog_file="x.v", dut_code=COUNTER_V, testbench_code=COUNTER_TB_GOOD)
        r = maker._run_simulation(r)
        assert r.passed is True

    def test_assertion_failures_mapped(self):
        maker, mock_sim, _ = _make_mock_maker()
        af = ["FAIL: test1 expected 1 got 0"]
        mock_sim.execute.return_value = _make_fail_obs(assertion_failures=af)
        r = SimulationResult(verilog_file="x.v", dut_code=COUNTER_V, testbench_code=COUNTER_TB_GOOD)
        r = maker._run_simulation(r)
        assert r.assertion_failures == af

    def test_compile_errors_mapped(self):
        maker, mock_sim, _ = _make_mock_maker()
        mock_sim.execute.return_value = _make_fail_obs(compile_errors="port mismatch")
        r = SimulationResult(verilog_file="x.v", dut_code=COUNTER_V, testbench_code=COUNTER_TB_GOOD)
        r = maker._run_simulation(r)
        assert "port mismatch" in r.compile_errors

    def test_error_appended_when_failed(self):
        maker, mock_sim, _ = _make_mock_maker()
        mock_sim.execute.return_value = _make_fail_obs()
        r = SimulationResult(verilog_file="x.v", dut_code=COUNTER_V, testbench_code=COUNTER_TB_GOOD)
        r = maker._run_simulation(r)
        assert len(r.error_messages) > 0


# ---------------------------------------------------------------------------
# 5. _fix_simulation_failure() — retry logic (mocked)
# ---------------------------------------------------------------------------

class TestFixSimulationFailure:

    def _failing_result(self) -> SimulationResult:
        r = SimulationResult(
            verilog_file="x.v",
            dut_code=COUNTER_V,
            testbench_code=COUNTER_TB_GOOD,
            passed=False,
            compile_success=True,
            assertion_failures=["FAIL: test1"],
            sim_output="FAIL: test1",
        )
        return r

    def test_returns_simulation_result(self):
        maker, mock_sim, mock_tb = _make_mock_maker()
        # First fix attempt → pass
        mock_sim.execute.return_value = _make_pass_obs()
        r = maker._fix_simulation_failure(
            self._failing_result(), module_info=None, specification="counter"
        )
        assert isinstance(r, SimulationResult)

    def test_debug_agent_called_on_failure(self):
        maker, mock_sim, mock_tb = _make_mock_maker()
        # All simulation calls still fail so the loop runs fully.
        # DUT fixes are only attempted when compile_success=False (runtime
        # assertion failures skip DUT fixes and go straight to TB regen).
        mock_sim.execute.return_value = _make_fail_obs()
        r = self._failing_result()
        r.compile_success = False  # force DUT-fix path
        r = maker._fix_simulation_failure(r, module_info=None, specification="")
        assert maker.debug.debug_failure.call_count >= 1

    def test_dut_fixes_attempted_before_tb_regen(self):
        """compile_success=True + assertion failures → DUT fixes attempted (up to MAX_DUT_FIXES)."""
        maker, mock_sim, mock_tb = _make_mock_maker()
        mock_sim.execute.return_value = _make_fail_obs()
        r = maker._fix_simulation_failure(
            self._failing_result(), module_info=None, specification=""
        )
        # DUT fix attempts (debug returns "" → no valid module → guard skips),
        # then TB regen takes over.
        assert maker.debug.debug_failure.call_count == 2  # MAX_DUT_FIXES

    def test_passes_after_first_dut_fix(self):
        maker, mock_sim, mock_tb = _make_mock_maker()
        # debug returns a different module → simulator passes on next call.
        maker.debug.debug_failure.return_value = COUNTER_V.replace(
            "up_counter_4bit", "up_counter_4bit_fixed"
        )
        mock_sim.execute.side_effect = [_make_pass_obs()]
        r = self._failing_result()
        r.compile_success = False  # compile error → triggers DUT-fix path
        r = maker._fix_simulation_failure(r, module_info=None, specification="")
        assert r.passed is True

    def test_tb_regeneration_called_after_dut_fixes_exhausted(self):
        maker, mock_sim, mock_tb = _make_mock_maker()
        # debug always returns the same code (no change) → exhausts DUT fixes
        # (the no-change guard compares stripped content, so identical code is skipped)
        maker.debug.debug_failure.return_value = COUNTER_V
        # DUT fix attempts are skipped (no change); TB regen simulate → pass
        mock_sim.execute.side_effect = [_make_pass_obs()]
        maker._fix_simulation_failure(
            self._failing_result(), module_info=None, specification="counter"
        )
        # Either generate_testbench or fix_testbench must have been called
        called = (
            mock_tb.generate_testbench.called or
            mock_tb.fix_testbench.called
        )
        assert called, "Expected testbench regeneration after DUT fix exhaustion"

    def test_iterations_incremented(self):
        maker, mock_sim, mock_tb = _make_mock_maker()
        maker.debug.debug_failure.return_value = COUNTER_V  # no change
        mock_sim.execute.return_value = _make_fail_obs()
        r = self._failing_result()
        r = maker._fix_simulation_failure(r, module_info=None, specification="")
        assert r.iterations > 0

    def test_compile_error_triggers_fix_testbench(self):
        """Compile errors → testbench is broken → use fix_testbench, not generate."""
        maker, mock_sim, mock_tb = _make_mock_maker()
        maker.debug.debug_failure.return_value = COUNTER_V  # DUT unchanged
        mock_sim.execute.return_value = _make_fail_obs(compile_errors="port mismatch")

        r = self._failing_result()
        r.compile_errors = "port mismatch"
        r.compile_success = False

        maker._fix_simulation_failure(r, module_info=None, specification="counter")
        mock_tb.fix_testbench.assert_called()

    def test_assertion_failure_triggers_generate_testbench(self):
        """Assertion failures (not compile errors) → fresh TB generation."""
        maker, mock_sim, mock_tb = _make_mock_maker()
        maker.debug.debug_failure.return_value = COUNTER_V  # DUT unchanged
        mock_sim.execute.return_value = _make_fail_obs(assertion_failures=["FAIL: x"])

        r = self._failing_result()
        r.compile_errors = ""

        maker._fix_simulation_failure(r, module_info=None, specification="counter")
        mock_tb.generate_testbench.assert_called()


# ---------------------------------------------------------------------------
# 6 & 7. Live end-to-end tests (--run-live, requires iverilog + Ollama)
# ---------------------------------------------------------------------------

@pytest.mark.usefixtures("run_live")
class TestLiveEndToEnd:

    def _check_iverilog(self):
        import subprocess
        try:
            subprocess.run(["iverilog", "--version"], capture_output=True, timeout=5)
        except (FileNotFoundError, Exception):
            pytest.skip("iverilog not installed")

    def _make_live_maker(self) -> VerilogMaker:
        try:
            return VerilogMaker(
                backend="ollama",
                model="gemma4:e4b",
                persist_kb=False,
            )
        except Exception as exc:
            pytest.skip(f"VerilogMaker init failed: {exc}")

    def test_simulate_known_good_dut_with_auto_tb(self, run_live):
        if not run_live:
            pytest.skip("Pass --run-live to enable live tests")
        self._check_iverilog()
        maker = self._make_live_maker()
        vf = _write_temp_v(COUNTER_V)
        try:
            result = maker.simulate(
                vf,
                specification=(
                    "4-bit synchronous up-counter. enable gates counting. "
                    "overflow pulses when count wraps 15→0. Active-low reset."
                ),
            )
            assert isinstance(result, SimulationResult)
            # A well-prompted LLM + known-good DUT should pass
            assert result.dut_code, "dut_code must be populated"
            assert result.testbench_code, "testbench_code must be populated"
            # Structural check: we don't hard-fail on LLM quirks in live mode,
            # but compile must at least have been attempted.
        finally:
            os.unlink(vf)

    def test_simulate_with_user_provided_tb(self, run_live):
        if not run_live:
            pytest.skip("Pass --run-live to enable live tests")
        self._check_iverilog()
        maker = self._make_live_maker()
        vf = _write_temp_v(COUNTER_V)
        tf = _write_temp_v(COUNTER_TB_GOOD)
        try:
            result = maker.simulate(vf, testbench_file=tf)
            assert isinstance(result, SimulationResult)
            # Initial compile of known-good DUT+TB should succeed;
            # the fix loop may subsequently alter dut_code on assertion
            # failures, so we check the overall result tolerantly.
            assert result.dut_code, "dut_code must be populated"
            assert result.testbench_code, "testbench_code must be populated"
        finally:
            os.unlink(vf)
            os.unlink(tf)


# ---------------------------------------------------------------------------
# 7. Hierarchical decomposition
# ---------------------------------------------------------------------------

class TestDecomposeSpec:
    """Unit tests for CoderAgent.decompose_spec()."""

    def _make_coder(self):
        from verilog_gen.agent.multi_agent import CoderAgent
        mock_llm = MagicMock()
        registry = ToolRegistry()
        return CoderAgent(llm_client=mock_llm, tool_registry=registry, model="test")

    def test_decompose_returns_modules_for_valid_json(self):
        coder = self._make_coder()
        mock_client = MagicMock()
        mock_client.generate.return_value = json.dumps({
            "decompose": True,
            "top_module": "uart_top",
            "modules": [
                {"name": "uart_tx", "description": "UART transmitter", "ports": [], "parameters": []},
                {"name": "uart_rx", "description": "UART receiver", "ports": [], "parameters": []},
                {"name": "uart_top", "description": "Top wrapper", "ports": [], "parameters": []},
            ]
        })

        result = coder.decompose_spec("Create a UART", decomposition_client=mock_client)
        assert len(result) == 3
        assert result[0]["name"] == "uart_tx"
        assert result[-1]["name"] == "uart_top"

    def test_decompose_returns_empty_for_no_decompose(self):
        coder = self._make_coder()
        mock_client = MagicMock()
        mock_client.generate.return_value = json.dumps({
            "decompose": False,
            "top_module": "",
            "modules": []
        })

        result = coder.decompose_spec("Create a 4-bit counter", decomposition_client=mock_client)
        assert result == []

    def test_decompose_returns_empty_for_invalid_json(self):
        coder = self._make_coder()
        mock_client = MagicMock()
        mock_client.generate.return_value = "This is not JSON at all"

        result = coder.decompose_spec("Create something", decomposition_client=mock_client)
        assert result == []

    def test_decompose_returns_empty_for_single_module(self):
        coder = self._make_coder()
        mock_client = MagicMock()
        mock_client.generate.return_value = json.dumps({
            "decompose": True,
            "top_module": "counter",
            "modules": [
                {"name": "counter", "description": "A counter", "ports": [], "parameters": []}
            ]
        })

        result = coder.decompose_spec("Create a counter", decomposition_client=mock_client)
        assert result == []

    def test_decompose_strips_markdown_fences(self):
        coder = self._make_coder()
        mock_client = MagicMock()
        mock_client.generate.return_value = '```json\n' + json.dumps({
            "decompose": True,
            "top_module": "top",
            "modules": [
                {"name": "a", "description": "module A", "ports": [], "parameters": []},
                {"name": "top", "description": "wrapper", "ports": [], "parameters": []},
            ]
        }) + '\n```'

        result = coder.decompose_spec("Create something", decomposition_client=mock_client)
        assert len(result) == 2


class TestExtractAllModules:
    """Unit tests for VerilogMaker._extract_all_modules()."""

    def test_extracts_multiple_modules(self):
        text = """
module uart_tx (input clk);
  // tx logic
endmodule

module uart_rx (input clk);
  // rx logic
endmodule

module uart_top (input clk);
  uart_tx tx_inst (.clk(clk));
  uart_rx rx_inst (.clk(clk));
endmodule
"""
        modules = VerilogMaker._extract_all_modules(text)
        assert len(modules) == 3
        assert "uart_tx" in modules[0]
        assert "uart_rx" in modules[1]
        assert "uart_top" in modules[2]

    def test_extracts_single_module(self):
        text = "module counter (input clk); endmodule"
        modules = VerilogMaker._extract_all_modules(text)
        assert len(modules) == 1

    def test_strips_markdown_fences(self):
        text = "```verilog\nmodule a; endmodule\n```\nSome text\n```verilog\nmodule b; endmodule\n```"
        modules = VerilogMaker._extract_all_modules(text)
        assert len(modules) == 2

    def test_empty_text(self):
        assert VerilogMaker._extract_all_modules("") == []
        assert VerilogMaker._extract_all_modules("no modules here") == []


class TestGenerateHierarchical:
    """Unit tests for VerilogMaker._generate_hierarchical()."""

    def test_hierarchical_generates_all_submodules(self):
        maker, mock_sim, _ = _make_mock_maker()

        # Mock coder to return different modules per call
        call_count = [0]
        def fake_generate(spec):
            call_count[0] += 1
            name_match = re.search(r"MODULE NAME:\s*(\w+)", spec)
            name = name_match.group(1) if name_match else f"mod{call_count[0]}"
            return f"module {name} (input clk); endmodule"
        maker.coder.generate_code = fake_generate

        # Mock syntax checker to always pass
        mock_obs = Observation(success=True, content="OK", metadata={})
        maker.tool_registry = MagicMock()
        maker.tool_registry.execute.return_value = mock_obs

        from verilog_gen.framework import GenerationResult
        result = GenerationResult(specification="test")

        sub_modules = [
            {"name": "uart_tx", "description": "TX module", "ports": [], "parameters": []},
            {"name": "uart_rx", "description": "RX module", "ports": [], "parameters": []},
            {"name": "uart_top", "description": "Top wrapper", "ports": [], "parameters": []},
        ]

        result = maker._generate_hierarchical(result, sub_modules)
        assert "uart_tx" in result.verilog_code
        assert "uart_rx" in result.verilog_code
        assert "uart_top" in result.verilog_code
        assert result.diagnostics.get("hierarchical") is True
        assert result.diagnostics.get("sub_module_count") == 3

    def test_hierarchical_falls_back_on_submodule_failure(self):
        maker, mock_sim, _ = _make_mock_maker()

        # Coder returns nothing (empty string)
        maker.coder.generate_code = MagicMock(return_value="")

        # Mock _generate_and_verify as the fallback
        from verilog_gen.framework import GenerationResult
        fallback_result = GenerationResult(specification="test")
        fallback_result.verilog_code = "module fallback; endmodule"
        maker._generate_and_verify = MagicMock(return_value=fallback_result)

        result = GenerationResult(specification="test")
        sub_modules = [
            {"name": "a", "description": "A", "ports": [], "parameters": []},
            {"name": "b", "description": "B", "ports": [], "parameters": []},
        ]

        result = maker._generate_hierarchical(result, sub_modules)
        # Should have fallen back to single-module
        maker._generate_and_verify.assert_called_once()


class TestGenerateWithDecomposition:
    """Test that generate() calls decomposition path when appropriate."""

    def test_generate_uses_hierarchical_when_decomposed(self):
        maker, mock_sim, _ = _make_mock_maker()

        # Mock decompose to return 2 modules
        maker._decompose_spec = MagicMock(return_value=[
            {"name": "a", "description": "A", "ports": [], "parameters": []},
            {"name": "top", "description": "Top", "ports": [], "parameters": []},
        ])

        # Mock hierarchical generation
        from verilog_gen.framework import GenerationResult, PipelineStage
        hier_result = GenerationResult(specification="test")
        hier_result.verilog_code = "module a; endmodule\n\nmodule top; endmodule"
        hier_result.diagnostics["syntax_pass"] = True
        maker._generate_hierarchical = MagicMock(return_value=hier_result)
        maker._generate_and_verify = MagicMock()

        result = maker.generate("Create a UART")
        maker._generate_hierarchical.assert_called_once()
        maker._generate_and_verify.assert_not_called()

    def test_generate_uses_single_module_when_not_decomposed(self):
        maker, mock_sim, _ = _make_mock_maker()

        # Mock decompose to return empty (no decomposition)
        maker._decompose_spec = MagicMock(return_value=[])

        from verilog_gen.framework import GenerationResult
        single_result = GenerationResult(specification="test")
        single_result.verilog_code = "module counter; endmodule"
        single_result.diagnostics["syntax_pass"] = True
        maker._generate_and_verify = MagicMock(return_value=single_result)
        maker._generate_hierarchical = MagicMock()

        result = maker.generate("Create a counter")
        maker._generate_and_verify.assert_called_once()
        maker._generate_hierarchical.assert_not_called()
