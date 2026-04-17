"""
Sanity tests for the hardened VerilogSimulator (Task 2).

Tests every distinct code-path introduced by the hardening:
  - Compile-phase errors (iverilog exits non-zero)
  - Simulation timeout (missing $finish)
  - Assertion failures (FAIL: lines in stdout)
  - Missing VCD file handled gracefully
  - Clean pass with self-checking assertions
  - Structured metadata keys always present

Run: python -m pytest test_verilog_simulator.py -v
"""

import os
import pytest

from verilog_gen.tools.verilog_tools import VerilogSimulator


# ──────────────────────────────────────────────────────────────────────────────
# Skip the whole module if iverilog is not installed
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def sim():
    s = VerilogSimulator()
    if not s.available:
        pytest.skip("iverilog not installed — skipping simulator tests")
    return s


# ──────────────────────────────────────────────────────────────────────────────
# Verilog snippets
# ──────────────────────────────────────────────────────────────────────────────

# A minimal but correct 4-bit counter DUT
COUNTER_DUT = """\
module up_counter_4bit (
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [3:0] count,
    output reg overflow
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count    <= 4'b0;
            overflow <= 1'b0;
        end else if (enable) begin
            if (count == 4'hF) begin
                count    <= 4'b0;
                overflow <= 1'b1;
            end else begin
                count    <= count + 1;
                overflow <= 1'b0;
            end
        end
    end
endmodule
"""

# Self-checking testbench that PASSES
TB_PASSING = """\
`timescale 1ns/1ps
module tb;
    reg clk, rst_n, enable;
    wire [3:0] count;
    wire overflow;
    integer fail_count;

    up_counter_4bit dut (
        .clk(clk), .rst_n(rst_n), .enable(enable),
        .count(count), .overflow(overflow)
    );

    initial clk = 0;
    always #5 clk = ~clk;

    initial begin
        $dumpfile("output.vcd");
        $dumpvars(0, tb);
        fail_count = 0;
        rst_n = 0; enable = 0;
        #20;
        rst_n = 1;
        // After reset, count must be 0
        @(posedge clk); #1;
        if (count !== 4'b0) begin
            $display("FAIL: expected count=0 after reset, got %0d", count);
            fail_count = fail_count + 1;
        end
        // Enable counting for 3 cycles
        enable = 1;
        repeat(3) @(posedge clk);
        #1;
        if (count !== 4'd3) begin
            $display("FAIL: expected count=3, got %0d", count);
            fail_count = fail_count + 1;
        end
        if (fail_count == 0) $display("TEST PASSED");
        else $display("TEST FAILED: %0d error(s)", fail_count);
        $finish;
    end
endmodule
"""

# TB with a deliberate wrong expected value → FAIL: line
TB_FAILING_ASSERTION = """\
`timescale 1ns/1ps
module tb;
    reg clk, rst_n, enable;
    wire [3:0] count;
    wire overflow;
    integer fail_count;

    up_counter_4bit dut (
        .clk(clk), .rst_n(rst_n), .enable(enable),
        .count(count), .overflow(overflow)
    );

    initial clk = 0;
    always #5 clk = ~clk;

    initial begin
        fail_count = 0;
        rst_n = 0; enable = 1;
        #20;
        rst_n = 1;
        @(posedge clk); #1;
        // Deliberately wrong: expecting 99 after reset
        if (count !== 4'd99) begin
            $display("FAIL: expected 99 got %0d", count);
            fail_count = fail_count + 1;
        end
        if (fail_count == 0) $display("TEST PASSED");
        else $display("TEST FAILED: %0d error(s)", fail_count);
        $finish;
    end
endmodule
"""

# TB that never calls $finish → triggers the timeout
TB_INFINITE = """\
`timescale 1ns/1ps
module tb;
    reg clk;
    initial clk = 0;
    always #5 clk = ~clk;   // runs forever
    // no $finish
endmodule
"""

# Testbench with a syntax error → compile fails
TB_COMPILE_ERROR = """\
`timescale 1ns/1ps
module tb;
    reg clk
    // missing semicolon above — iverilog will error
    initial begin $finish; end
endmodule
"""

# DUT with a wrong port name in testbench → compile fails differently
TB_WRONG_PORT = """\
`timescale 1ns/1ps
module tb;
    reg clk, rst_n, enable;
    wire [3:0] count;
    wire overflow;

    up_counter_4bit dut (
        .clk(clk), .rst_n(rst_n), .enable(enable),
        .count(count), .overflow(overflow),
        .nonexistent_port(1'b0)   // bad port
    );

    initial clk = 0;
    always #5 clk = ~clk;
    initial begin #100; $finish; end
endmodule
"""


# ──────────────────────────────────────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestMetadataKeys:
    """Every Observation must carry all structured metadata keys."""

    REQUIRED_KEYS = {
        "compile_success", "sim_success",
        "assertion_failures", "vcd_file", "sim_output", "compile_errors",
    }

    def _check(self, obs):
        for key in self.REQUIRED_KEYS:
            assert key in obs.metadata, f"Missing metadata key: {key}"

    def test_passing_has_all_keys(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_PASSING)
        self._check(obs)

    def test_compile_failure_has_all_keys(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_COMPILE_ERROR)
        self._check(obs)

    def test_assertion_failure_has_all_keys(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_FAILING_ASSERTION)
        self._check(obs)


class TestCleanPass:
    """Correct DUT + correct self-checking TB → success=True."""

    def test_success_flag(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_PASSING)
        assert obs.success is True

    def test_compile_success(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_PASSING)
        assert obs.metadata["compile_success"] is True

    def test_sim_success(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_PASSING)
        assert obs.metadata["sim_success"] is True

    def test_no_assertion_failures(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_PASSING)
        assert obs.metadata["assertion_failures"] == []

    def test_vcd_file_exists(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_PASSING)
        vcd = obs.metadata["vcd_file"]
        assert vcd is not None
        assert os.path.exists(vcd)

    def test_test_passed_in_output(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_PASSING)
        assert "TEST PASSED" in obs.metadata["sim_output"]


class TestCompileFailure:
    """iverilog exits non-zero → compile_success=False, no sim attempted."""

    def test_success_false(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_COMPILE_ERROR)
        assert obs.success is False

    def test_compile_success_false(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_COMPILE_ERROR)
        assert obs.metadata["compile_success"] is False

    def test_sim_success_false(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_COMPILE_ERROR)
        assert obs.metadata["sim_success"] is False

    def test_compile_errors_populated(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_COMPILE_ERROR)
        assert obs.metadata["compile_errors"]  # non-empty string

    def test_no_vcd(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_COMPILE_ERROR)
        assert obs.metadata["vcd_file"] is None

    def test_wrong_port_also_compile_fails(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_WRONG_PORT)
        assert obs.metadata["compile_success"] is False


class TestAssertionFailures:
    """TB with a wrong expected value → FAIL: lines parsed into metadata."""

    def test_success_false(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_FAILING_ASSERTION)
        assert obs.success is False

    def test_compile_succeeded(self, sim):
        # TB compiled fine — it's a semantic failure
        obs = sim.execute(COUNTER_DUT, TB_FAILING_ASSERTION)
        assert obs.metadata["compile_success"] is True

    def test_sim_success_false(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_FAILING_ASSERTION)
        assert obs.metadata["sim_success"] is False

    def test_assertion_failures_list_populated(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_FAILING_ASSERTION)
        failures = obs.metadata["assertion_failures"]
        assert isinstance(failures, list)
        assert len(failures) >= 1

    def test_fail_line_content(self, sim):
        obs = sim.execute(COUNTER_DUT, TB_FAILING_ASSERTION)
        failures = obs.metadata["assertion_failures"]
        assert any("FAIL:" in f for f in failures)


class TestSimulationTimeout:
    """TB without $finish must time out, not hang forever."""

    def test_success_false_on_timeout(self, sim):
        # Patch the timeout to something very small so the test completes quickly
        original = VerilogSimulator.SIM_TIMEOUT
        VerilogSimulator.SIM_TIMEOUT = 3  # 3 seconds
        try:
            obs = sim.execute(COUNTER_DUT, TB_INFINITE)
        finally:
            VerilogSimulator.SIM_TIMEOUT = original
        assert obs.success is False

    def test_timed_out_flag(self, sim):
        original = VerilogSimulator.SIM_TIMEOUT
        VerilogSimulator.SIM_TIMEOUT = 3
        try:
            obs = sim.execute(COUNTER_DUT, TB_INFINITE)
        finally:
            VerilogSimulator.SIM_TIMEOUT = original
        assert obs.metadata.get("timed_out") is True

    def test_compile_succeeded_before_timeout(self, sim):
        original = VerilogSimulator.SIM_TIMEOUT
        VerilogSimulator.SIM_TIMEOUT = 3
        try:
            obs = sim.execute(COUNTER_DUT, TB_INFINITE)
        finally:
            VerilogSimulator.SIM_TIMEOUT = original
        # Compile should have succeeded; only the sim timed out
        assert obs.metadata["compile_success"] is True


class TestMissingVCD:
    """_parse_vcd must not raise when the VCD file does not exist."""

    def test_parse_vcd_missing_file(self, sim):
        result = sim._parse_vcd("/tmp/_nonexistent_file_12345.vcd")
        assert "No VCD" in result  # returns a descriptive string, no exception

    def test_parse_vcd_empty_file(self, tmp_path, sim):
        empty = tmp_path / "empty.vcd"
        empty.write_text("")
        result = sim._parse_vcd(str(empty))
        # Should mention 0 signals or similar — must not raise
        assert isinstance(result, str)

    def test_parse_vcd_valid_stub(self, tmp_path, sim):
        vcd = tmp_path / "stub.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$var wire 1 ! clk $end\n"
            "$var wire 4 # count $end\n"
            "$enddefinitions $end\n"
        )
        result = sim._parse_vcd(str(vcd))
        assert "2" in result  # "2 signal(s)"


class TestUnavailableSimulator:
    """When iverilog is absent the Observation must still carry all keys."""

    def test_unavailable_returns_structured_metadata(self):
        sim = VerilogSimulator()
        sim.available = False  # force the unavailable branch
        obs = sim.execute(COUNTER_DUT, TB_PASSING)
        assert obs.success is False
        for key in {"compile_success", "sim_success", "assertion_failures",
                    "vcd_file", "sim_output", "compile_errors"}:
            assert key in obs.metadata, f"Missing key when unavailable: {key}"
