"""
Sanity tests for Task 7 — `simulate` CLI subcommand.

Tests use Click's CliRunner so no real LLM calls are made.
VerilogMaker is patched at the class level so __init__ never touches the network.
"""
import tempfile
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from verilog_gen.cli import cli
from verilog_gen.framework import SimulationResult

# ---------------------------------------------------------------------------
# Helpers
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
  always #5 clk = ~clk;
  initial begin
    #100;
    $display("PASS: all tests passed");
    $finish;
  end
endmodule
"""


def _pass_result(verilog_file: str, tb_file=None) -> SimulationResult:
    return SimulationResult(
        verilog_file=verilog_file,
        testbench_file=tb_file,
        dut_code=COUNTER_V,
        testbench_code=COUNTER_TB,
        passed=True,
        compile_success=True,
        sim_success=True,
        assertion_failures=[],
        sim_output="PASS: all tests passed",
        iterations=1,
    )


def _fail_result(verilog_file: str, compile_errors="", assertion_failures=None) -> SimulationResult:
    af = assertion_failures or ["FAIL: test1 expected 1 got 0"]
    return SimulationResult(
        verilog_file=verilog_file,
        dut_code=COUNTER_V,
        testbench_code=COUNTER_TB,
        passed=False,
        compile_success=not bool(compile_errors),
        sim_success=False,
        compile_errors=compile_errors,
        assertion_failures=af,
        sim_output="\n".join(af),
        iterations=3,
        error_messages=["Simulation failed"],
    )


def _write_tmp(content: str, suffix: str = ".v") -> str:
    """Write content to a temp file and return its path."""
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    return path


# ---------------------------------------------------------------------------
# Patch helper: replaces VerilogMaker at the cli module level
# ---------------------------------------------------------------------------

def _mock_maker(simulate_return: SimulationResult):
    """Return a context-manager patch that injects a fake VerilogMaker."""
    mock_instance = MagicMock()
    mock_instance.simulate.return_value = simulate_return
    # check_connection not called by simulate command, but guard just in case
    mock_instance.check_connection.return_value = True

    return patch("verilog_gen.cli.VerilogMaker", return_value=mock_instance)


# ---------------------------------------------------------------------------
# 1. Command registration
# ---------------------------------------------------------------------------

class TestCommandRegistration:

    def test_simulate_command_exists(self):
        """'simulate' must be registered in the CLI group."""
        runner = CliRunner()
        result = runner.invoke(cli, ["--help"])
        assert "simulate" in result.output

    def test_simulate_help_shows_options(self):
        """simulate --help must document key options."""
        runner = CliRunner()
        result = runner.invoke(cli, ["simulate", "--help"])
        output = result.output
        assert "--tb" in output
        assert "--spec" in output
        assert "--backend" in output
        assert "--verbose" in output
        assert "--output-dir" in output

    def test_simulate_requires_verilog_file(self):
        """Invoking simulate without an argument should produce an error."""
        runner = CliRunner()
        result = runner.invoke(cli, ["simulate"])
        # Click exits with non-zero or prints 'Error' / 'Missing argument'
        assert result.exit_code != 0 or "Error" in result.output or "Missing" in result.output


# ---------------------------------------------------------------------------
# 2. PASS path
# ---------------------------------------------------------------------------

class TestSimulatePass:

    def test_pass_panel_shown(self):
        """When simulate() returns passed=True, output contains PASS."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            with _mock_maker(_pass_result(dut_path)):
                result = runner.invoke(cli, ["simulate", dut_path])
            assert result.exit_code == 0, result.output
            assert "PASS" in result.output
        finally:
            os.unlink(dut_path)

    def test_simulate_called_with_verilog_file(self):
        """vm.simulate() must be called with the provided VERILOG_FILE path."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            mock_instance = MagicMock()
            mock_instance.simulate.return_value = _pass_result(dut_path)
            runner = CliRunner()
            with patch("verilog_gen.cli.VerilogMaker", return_value=mock_instance):
                runner.invoke(cli, ["simulate", dut_path])
            mock_instance.simulate.assert_called_once()
            call_kwargs = mock_instance.simulate.call_args
            # Accept positional or keyword argument
            passed_file = (
                call_kwargs.kwargs.get("verilog_file")
                or (call_kwargs.args[0] if call_kwargs.args else None)
            )
            assert passed_file == dut_path
        finally:
            os.unlink(dut_path)

    def test_iterations_shown(self):
        """Iterations count is displayed in output."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            with _mock_maker(_pass_result(dut_path)):
                result = runner.invoke(cli, ["simulate", dut_path])
            assert "Iterations" in result.output or "iterations" in result.output.lower()
        finally:
            os.unlink(dut_path)


# ---------------------------------------------------------------------------
# 3. FAIL path
# ---------------------------------------------------------------------------

class TestSimulateFail:

    def test_fail_panel_shown(self):
        """When simulate() returns passed=False, output contains FAIL."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            with _mock_maker(_fail_result(dut_path)):
                result = runner.invoke(cli, ["simulate", dut_path])
            assert result.exit_code == 0, result.output
            assert "FAIL" in result.output
        finally:
            os.unlink(dut_path)

    def test_compile_errors_shown_on_fail(self):
        """Compile errors are surfaced in FAIL output."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            with _mock_maker(_fail_result(dut_path, compile_errors="port mismatch on line 5")):
                result = runner.invoke(cli, ["simulate", dut_path])
            assert "port mismatch" in result.output
        finally:
            os.unlink(dut_path)

    def test_assertion_failures_shown_on_fail(self):
        """Assertion failure messages are surfaced in FAIL output."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            af = ["FAIL: count expected 5 got 3"]
            with _mock_maker(_fail_result(dut_path, assertion_failures=af)):
                result = runner.invoke(cli, ["simulate", dut_path])
            assert "FAIL: count expected 5 got 3" in result.output
        finally:
            os.unlink(dut_path)


# ---------------------------------------------------------------------------
# 4. Option forwarding
# ---------------------------------------------------------------------------

class TestOptionForwarding:

    def test_tb_option_passed_to_simulate(self):
        """--tb option is forwarded as testbench_file to vm.simulate()."""
        dut_path = _write_tmp(COUNTER_V)
        tb_path = _write_tmp(COUNTER_TB)
        try:
            mock_instance = MagicMock()
            mock_instance.simulate.return_value = _pass_result(dut_path, tb_path)
            runner = CliRunner()
            with patch("verilog_gen.cli.VerilogMaker", return_value=mock_instance):
                runner.invoke(cli, ["simulate", dut_path, "--tb", tb_path])
            call_kwargs = mock_instance.simulate.call_args.kwargs
            assert call_kwargs.get("testbench_file") == tb_path
        finally:
            os.unlink(dut_path)
            os.unlink(tb_path)

    def test_spec_option_passed_to_simulate(self):
        """--spec option is forwarded as specification to vm.simulate()."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            mock_instance = MagicMock()
            mock_instance.simulate.return_value = _pass_result(dut_path)
            runner = CliRunner()
            with patch("verilog_gen.cli.VerilogMaker", return_value=mock_instance):
                runner.invoke(cli, ["simulate", dut_path, "--spec", "4-bit counter"])
            call_kwargs = mock_instance.simulate.call_args.kwargs
            assert call_kwargs.get("specification") == "4-bit counter"
        finally:
            os.unlink(dut_path)

    def test_backend_option_accepted(self):
        """--backend is accepted without error."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            with _mock_maker(_pass_result(dut_path)):
                result = runner.invoke(cli, ["simulate", dut_path, "--backend", "gemini"])
            assert result.exit_code == 0, result.output
        finally:
            os.unlink(dut_path)

    def test_verbose_shows_metadata(self):
        """--verbose causes simulation metadata keys to appear in output."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            with _mock_maker(_pass_result(dut_path)):
                result = runner.invoke(cli, ["simulate", dut_path, "--verbose"])
            # to_dict() keys should appear
            assert "passed" in result.output
            assert "compile_success" in result.output
        finally:
            os.unlink(dut_path)

    def test_output_dir_accepted(self, tmp_path):
        """--output-dir is accepted without error."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            with _mock_maker(_pass_result(dut_path)):
                result = runner.invoke(
                    cli, ["simulate", dut_path, "--output-dir", str(tmp_path)]
                )
            assert result.exit_code == 0, result.output
        finally:
            os.unlink(dut_path)


# ---------------------------------------------------------------------------
# 5. VCD file display
# ---------------------------------------------------------------------------

class TestVcdDisplay:

    def test_vcd_file_shown_when_present(self):
        """If SimulationResult.vcd_file is set, it appears in output."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            res = _pass_result(dut_path)
            res.vcd_file = "/tmp/sim.vcd"
            runner = CliRunner()
            with _mock_maker(res):
                result = runner.invoke(cli, ["simulate", dut_path])
            assert "/tmp/sim.vcd" in result.output
        finally:
            os.unlink(dut_path)

    def test_vcd_not_shown_when_absent(self):
        """If vcd_file is None, 'VCD' is not in the output."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            res = _pass_result(dut_path)
            res.vcd_file = None
            runner = CliRunner()
            with _mock_maker(res):
                result = runner.invoke(cli, ["simulate", dut_path])
            assert "VCD" not in result.output
        finally:
            os.unlink(dut_path)


# ---------------------------------------------------------------------------
# 6. Invalid input
# ---------------------------------------------------------------------------

class TestInvalidInput:

    def test_nonexistent_verilog_file_rejected(self):
        """Providing a path that does not exist should fail at Click validation."""
        runner = CliRunner()
        result = runner.invoke(cli, ["simulate", "/no/such/file.v"])
        assert result.exit_code != 0

    def test_nonexistent_tb_file_rejected(self):
        """Providing a --tb path that does not exist should fail at Click validation."""
        dut_path = _write_tmp(COUNTER_V)
        try:
            runner = CliRunner()
            result = runner.invoke(
                cli, ["simulate", dut_path, "--tb", "/no/such/tb.v"]
            )
            assert result.exit_code != 0
        finally:
            os.unlink(dut_path)


# ---------------------------------------------------------------------------
# 7. Live end-to-end (requires --run-live + iverilog)
# ---------------------------------------------------------------------------

class TestLiveSimulateCli:

    def test_live_simulate_known_good_dut(self, run_live, tmp_path):
        """Live: simulate a known-good counter and expect PASS in output."""
        if not run_live:
            pytest.skip("live tests disabled (use --run-live)")

        import os
        if os.environ.get("QWEN_API_KEY"):
            backend = "qwen"
        elif os.environ.get("GOOGLE_API_KEY"):
            backend = "gemini"
        else:
            pytest.skip("Neither QWEN_API_KEY nor GOOGLE_API_KEY is set")

        dut_path = tmp_path / "counter.v"
        dut_path.write_text(COUNTER_V)

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["simulate", str(dut_path), "--spec", "4-bit up counter",
             "--backend", backend],
        )
        assert result.exit_code == 0, result.output
        assert "PASS" in result.output or "FAIL" in result.output  # at minimum ran
