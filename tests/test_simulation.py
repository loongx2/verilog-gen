"""
Task 8 — Smoke tests for the simulation pipeline.

Covers:
  1. parse_module() unit tests — counter and parameterised FIFO
  2. End-to-end simulate() on a known-good DUT (requires --run-live)
  3. User-provided testbench path (requires --run-live)
  4. Regression guard: GenerationResult.success from test_generation still works
  5. VCD directory is within the repo (not /tmp)
"""
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from verilog_gen.tools.module_parser import ModuleInterface, Port, Parameter, parse_module
from verilog_gen.framework import VerilogMaker, GenerationResult, SimulationResult

# ---------------------------------------------------------------------------
# Fixtures and helpers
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

COUNTER_TB = """\
`timescale 1ns/1ps
module tb;
  reg clk = 0;
  reg rst_n = 0;
  reg enable = 0;
  wire [3:0] count;
  wire overflow;
  integer fail_count = 0;

  always #5 clk = ~clk;

  up_counter_4bit dut (
    .clk(clk), .rst_n(rst_n), .enable(enable),
    .count(count), .overflow(overflow)
  );

  initial begin
    $dumpfile("output.vcd");
    $dumpvars(0, tb);

    // Release reset after two cycles
    #12 rst_n = 1;
    enable = 1;

    // Wait several clock cycles and check count advances
    @(posedge clk); #1;
    @(posedge clk); #1;
    @(posedge clk); #1;
    if (count !== 3) begin
      $display("FAIL: count expected 3 got %0d", count);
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

PARAMETERISED_FIFO_V = """\
module sync_fifo #(
    parameter DATA_WIDTH = 8,
    parameter DEPTH      = 16
) (
    input  wire                  clk,
    input  wire                  rst_n,
    input  wire                  wr_en,
    input  wire                  rd_en,
    input  wire [DATA_WIDTH-1:0] din,
    output reg  [DATA_WIDTH-1:0] dout,
    output wire                  full,
    output wire                  empty
);
    // body omitted for parser tests
endmodule
"""

SIMPLE_V = """\
module simple (
    input  wire a,
    input  wire b,
    output wire y
);
    assign y = a & b;
endmodule
"""

SIMPLE_TB = """\
`timescale 1ns/1ps
module tb;
  reg a = 0, b = 0;
  wire y;
  integer fail_count = 0;

  simple dut (.a(a), .b(b), .y(y));

  initial begin
    $dumpfile("output.vcd");
    $dumpvars(0, tb);

    #10 a = 1; b = 1; #10;
    if (y !== 1) begin
      $display("FAIL: y expected 1 got %0b", y);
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


def _write_tmp(content: str, suffix: str = ".v") -> str:
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    return path


# ---------------------------------------------------------------------------
# 1. parse_module() — counter
# ---------------------------------------------------------------------------

class TestParseModuleCounter:

    def setup_method(self):
        self.mi = parse_module(COUNTER_V)

    def test_module_name(self):
        assert self.mi.name == "up_counter_4bit"

    def test_has_four_ports(self):
        assert len(self.mi.ports) == 5

    def test_inputs_are_three(self):
        assert len(self.mi.inputs()) == 3

    def test_outputs_are_two(self):
        assert len(self.mi.outputs()) == 2

    def test_has_clock(self):
        assert self.mi.has_clock()

    def test_has_reset(self):
        assert self.mi.has_reset()

    def test_clock_name(self):
        assert self.mi.clock_name() == "clk"

    def test_reset_name(self):
        assert self.mi.reset_name() == "rst_n"

    def test_count_port_direction(self):
        count_port = self.mi.port_by_name("count")
        assert count_port is not None
        assert count_port.direction == "output"

    def test_count_port_width(self):
        count_port = self.mi.port_by_name("count")
        assert "[3:0]" in count_port.width

    def test_no_parameters(self):
        assert self.mi.parameters == []

    def test_format_for_prompt_includes_name(self):
        prompt_text = self.mi.format_for_prompt()
        assert "up_counter_4bit" in prompt_text

    def test_format_for_prompt_includes_port(self):
        prompt_text = self.mi.format_for_prompt()
        assert "count" in prompt_text


# ---------------------------------------------------------------------------
# 2. parse_module() — parameterised FIFO
# ---------------------------------------------------------------------------

class TestParseModuleFifo:

    def setup_method(self):
        self.mi = parse_module(PARAMETERISED_FIFO_V)

    def test_module_name(self):
        assert self.mi.name == "sync_fifo"

    def test_has_parameters(self):
        assert len(self.mi.parameters) == 2

    def test_data_width_parameter(self):
        param_names = [p.name for p in self.mi.parameters]
        assert "DATA_WIDTH" in param_names

    def test_depth_parameter_default(self):
        depth = next(p for p in self.mi.parameters if p.name == "DEPTH")
        assert "16" in depth.default

    def test_din_port_width_uses_parameter(self):
        din = self.mi.port_by_name("din")
        assert din is not None
        assert "DATA_WIDTH" in din.width

    def test_full_port_is_output(self):
        full = self.mi.port_by_name("full")
        assert full is not None
        assert full.direction == "output"

    def test_has_clock(self):
        assert self.mi.has_clock()

    def test_has_reset(self):
        assert self.mi.has_reset()

    def test_format_for_prompt_shows_parameter_section(self):
        text = self.mi.format_for_prompt()
        assert "DATA_WIDTH" in text
        assert "Parameters" in text


# ---------------------------------------------------------------------------
# 3. parse_module() — edge cases
# ---------------------------------------------------------------------------

class TestParseModuleEdgeCases:

    def test_simple_combinational(self):
        mi = parse_module(SIMPLE_V)
        assert mi.name == "simple"
        assert len(mi.inputs()) == 2
        assert len(mi.outputs()) == 1
        assert not mi.has_clock()
        assert not mi.has_reset()

    def test_raises_on_no_module(self):
        with pytest.raises(ValueError, match="No 'module"):
            parse_module("// just a comment\nassign y = 0;")


# ---------------------------------------------------------------------------
# 4. VCD directory is inside the repo
# ---------------------------------------------------------------------------

class TestVcdDirectory:

    def test_simulator_work_dir_inside_repo(self):
        """VerilogMaker.simulator.work_dir must resolve to the repo vcd/ dir."""
        with patch("verilog_gen.framework.OllamaClient"), \
             patch("verilog_gen.framework.GeminiClient"), \
             patch("verilog_gen.framework.VerilogKnowledgeBase") as MockKB:
            MockKB.return_value.search_by_category.return_value = []
            MockKB.return_value.load_default_knowledge.return_value = None
            maker = VerilogMaker(backend="ollama", model="test-model")

        repo_root = Path(__file__).resolve().parent.parent
        vcd_dir = repo_root / "vcd"
        assert Path(maker.simulator.work_dir).resolve() == vcd_dir.resolve()

    def test_vcd_dir_exists(self):
        repo_root = Path(__file__).resolve().parent.parent
        assert (repo_root / "vcd").is_dir()

    def test_gitkeep_present(self):
        repo_root = Path(__file__).resolve().parent.parent
        assert (repo_root / "vcd" / ".gitkeep").exists()


# ---------------------------------------------------------------------------
# 5. GenerationResult regression guard
# ---------------------------------------------------------------------------

class TestGenerationResultRegression:
    """Ensure GenerationResult.success and to_dict() still work after Task 6."""

    def test_success_attribute_exists(self):
        r = GenerationResult(specification="test spec")
        assert hasattr(r, "success")

    def test_to_dict_has_expected_keys(self):
        r = GenerationResult(specification="test spec")
        d = r.to_dict()
        for key in ("success", "pipeline_stage", "iterations",
                    "error_count", "output_file", "timestamp"):
            assert key in d, f"Missing key '{key}' in GenerationResult.to_dict()"

    def test_output_file_defaults_to_empty_string(self):
        r = GenerationResult(specification="test spec")
        assert r.output_file == ""


# ---------------------------------------------------------------------------
# 6. End-to-end live tests (require --run-live + iverilog)
# ---------------------------------------------------------------------------

class TestLiveSimulatePipeline:

    def test_simulate_known_good_dut_auto_tb(self, run_live, tmp_path):
        """Live: simulate a simple combinational DUT; TB auto-generated."""
        if not run_live:
            pytest.skip("live tests disabled (use --run-live)")

        dut_path = tmp_path / "simple.v"
        dut_path.write_text(SIMPLE_V)

        maker = VerilogMaker(backend="ollama", model="qwen3.5:9b")
        result = maker.simulate(
            verilog_file=str(dut_path),
            specification="AND gate: y = a & b",
        )

        assert isinstance(result, SimulationResult)
        # The fix loop may alter dut_code, so only check it starts valid
        assert result.dut_code, "dut_code must be populated"
        # We do not assert passed=True because TB is LLM-generated;
        # at minimum we expect the pipeline ran without raising.
        assert result.iterations >= 0

    def test_simulate_with_user_provided_tb(self, run_live, tmp_path):
        """Live: simulate a known-good DUT with a hand-written testbench."""
        if not run_live:
            pytest.skip("live tests disabled (use --run-live)")

        dut_path = tmp_path / "simple.v"
        tb_path = tmp_path / "tb.v"
        dut_path.write_text(SIMPLE_V)
        tb_path.write_text(SIMPLE_TB)

        maker = VerilogMaker(backend="ollama", model="qwen3.5:9b")
        result = maker.simulate(
            verilog_file=str(dut_path),
            testbench_file=str(tb_path),
        )

        assert result.passed is True, (
            f"Expected simulation to pass.\n"
            f"compile_errors: {result.compile_errors}\n"
            f"sim_output: {result.sim_output}\n"
            f"assertion_failures: {result.assertion_failures}"
        )

    def test_simulate_counter_with_user_tb(self, run_live, tmp_path):
        """Live: 4-bit counter + hand-written testbench → passed=True."""
        if not run_live:
            pytest.skip("live tests disabled (use --run-live)")

        dut_path = tmp_path / "counter.v"
        tb_path = tmp_path / "counter_tb.v"
        dut_path.write_text(COUNTER_V)
        tb_path.write_text(COUNTER_TB)

        maker = VerilogMaker(backend="ollama", model="qwen3.5:9b")
        result = maker.simulate(
            verilog_file=str(dut_path),
            testbench_file=str(tb_path),
        )

        assert result.passed is True, (
            f"Counter simulation failed.\n"
            f"compile_errors: {result.compile_errors}\n"
            f"sim_output: {result.sim_output}\n"
            f"assertion_failures: {result.assertion_failures}"
        )
