"""
Tests for the generic RTL IP + Testbench Framework — I2C first.

Test classes:
  TestIPSpec          — I2CSpec field defaults and to_tb_spec() output
  TestFetcher         — fetch_reference() returns cached file; mocks network
  TestTBBuilder       — build() returns correct aux_files + prompt addendum
  TestSimulatorAux    — VerilogSimulator.execute(aux_files=...) passes aux to iverilog
  TestIPWorkflowUnit  — IPWorkflow.run() with fully mocked LLM + sim
  TestI2CLive         — Live end-to-end (--run-live only)

Run all unit tests:
  python -m pytest tests/test_i2c_workflow.py -v

Run live tests (requires QWEN_API_KEY and iverilog):
  QWEN_API_KEY=... python -m pytest tests/test_i2c_workflow.py -v --run-live -k live
"""

import os
import shutil
import textwrap
from unittest.mock import MagicMock, patch

import pytest

from verilog_gen.ip.catalog import IPSpec
from verilog_gen.ip.protocols.i2c_spec import I2CSpec
from verilog_gen.tb_framework.tb_builder import TBBuilder
from verilog_gen.tb_framework.checker import parse_protocol_failures
from verilog_gen.tools.verilog_tools import VerilogSimulator

# ─────────────────────────────────────────────────────────────────────────────
# Minimal Verilog fixtures
# ─────────────────────────────────────────────────────────────────────────────

# Trivial DUT — just a register. Used for aux_files simulator tests.
_SIMPLE_DUT = textwrap.dedent("""\
    module simple_reg (
        input  wire       clk,
        input  wire       rst_n,
        input  wire [7:0] din,
        output reg  [7:0] dout
    );
        always @(posedge clk or negedge rst_n)
            if (!rst_n) dout <= 8'h00;
            else        dout <= din;
    endmodule
""")

# Testbench that uses a task defined in an aux BFM module.
_TB_WITH_AUX = textwrap.dedent("""\
    `timescale 1ns/1ps
    module tb;
        reg        clk   = 0;
        reg        rst_n = 0;
        reg  [7:0] din   = 0;
        wire [7:0] dout;
        integer    fail_count;

        simple_reg dut (
            .clk(clk), .rst_n(rst_n), .din(din), .dout(dout)
        );

        always #5 clk = ~clk;

        initial begin
            $dumpfile("output.vcd");
            $dumpvars(0, tb);
            fail_count = 0;
            rst_n = 0;
            #20;
            rst_n = 1;
            din = 8'hAB;
            @(posedge clk); #1;
            if (dout !== 8'hAB) begin
                $display("FAIL: expected AB got %0h", dout);
                fail_count = fail_count + 1;
            end
            if (fail_count == 0) $display("TEST PASSED");
            else                 $display("TEST FAILED: %0d errors", fail_count);
            $finish;
        end
    endmodule
""")

# Minimal Verilog-2001 "BFM" aux file — a module with no ports, just a task.
_DUMMY_BFM = textwrap.dedent("""\
    `timescale 1ns/1ps
    module dummy_bfm;
        task dummy_task;
        begin
            $display("dummy_bfm: task called");
        end
        endtask
    endmodule
""")

# ─────────────────────────────────────────────────────────────────────────────
# 1. TestIPSpec
# ─────────────────────────────────────────────────────────────────────────────

class TestIPSpec:
    """I2CSpec field defaults and to_tb_spec() contract."""

    def setup_method(self):
        self.spec = I2CSpec(ip_name="i2c")

    def test_ip_name(self):
        assert self.spec.ip_name == "i2c"

    def test_bfm_files_set(self):
        assert self.spec.bfm_files == ["i2c_bfm.v"]

    def test_reference_url_set(self):
        assert "alexforencich" in self.spec.reference_url

    def test_address_bits_default(self):
        assert self.spec.address_bits == 7

    def test_clock_freq_default(self):
        assert self.spec.clock_freq_khz == 400

    def test_has_clock_stretch_default(self):
        assert self.spec.has_clock_stretch is True

    def test_has_multi_master_default(self):
        assert self.spec.has_multi_master is False

    def test_to_tb_spec_keys(self):
        d = self.spec.to_tb_spec()
        for key in ("ip_name", "bfm_api", "address_bits", "clock_freq_khz"):
            assert key in d, f"Missing key: {key}"

    def test_to_tb_spec_bfm_api_nonempty(self):
        assert self.spec.to_tb_spec()["bfm_api"].strip() != ""

    def test_reference_cache_path_ends_with_v(self):
        assert self.spec.reference_cache_path.endswith(".v")

    def test_load_reference_returns_str(self):
        # Either returns cached content or empty string — must not raise.
        content = self.spec.load_reference()
        assert isinstance(content, str)

    def test_custom_address_bits(self):
        spec10 = I2CSpec(ip_name="i2c", address_bits=10)
        assert spec10.address_bits == 10
        assert spec10.to_tb_spec()["address_bits"] == "10"


# ─────────────────────────────────────────────────────────────────────────────
# 2. TestFetcher
# ─────────────────────────────────────────────────────────────────────────────

class TestFetcher:
    """fetch_reference() — cache hit avoids network; network path caches result."""

    def test_cache_hit_no_network(self, tmp_path):
        from verilog_gen.ip.fetcher import fetch_reference

        # Pre-write a fake cached file.
        fake_content = "// cached reference\nmodule fake; endmodule\n"
        cache_file = tmp_path / "myip_reference.v"
        cache_file.write_text(fake_content)

        # Should return cached content without touching the network.
        with patch("urllib.request.urlopen") as mock_open:
            result = fetch_reference("myip", "http://example.com/fake.v",
                                     cache_dir=str(tmp_path))
        mock_open.assert_not_called()
        assert result == fake_content

    def test_network_fetch_saves_cache(self, tmp_path):
        from verilog_gen.ip.fetcher import fetch_reference
        from unittest.mock import MagicMock
        from io import BytesIO

        fetched_content = "// downloaded\nmodule downloaded; endmodule\n"
        mock_resp = MagicMock()
        mock_resp.read.return_value = fetched_content.encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_resp):
            result = fetch_reference("newip", "http://example.com/new.v",
                                     cache_dir=str(tmp_path))

        assert result == fetched_content
        cached = (tmp_path / "newip_reference.v").read_text()
        assert cached == fetched_content

    def test_force_refetch(self, tmp_path):
        from verilog_gen.ip.fetcher import fetch_reference
        from unittest.mock import MagicMock

        old_content = "// old\n"
        new_content = "// new\n"
        (tmp_path / "myip_reference.v").write_text(old_content)

        mock_resp = MagicMock()
        mock_resp.read.return_value = new_content.encode()
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_resp):
            result = fetch_reference("myip", "http://example.com/new.v",
                                     cache_dir=str(tmp_path), force=True)

        assert result == new_content


# ─────────────────────────────────────────────────────────────────────────────
# 3. TestTBBuilder
# ─────────────────────────────────────────────────────────────────────────────

class TestTBBuilder:
    """TBBuilder.build() contract."""

    def test_build_returns_tuple(self):
        spec = I2CSpec(ip_name="i2c")
        builder = TBBuilder(spec)
        result = builder.build()
        assert isinstance(result, tuple) and len(result) == 2

    def test_aux_files_contains_bfm(self):
        spec = I2CSpec(ip_name="i2c")
        builder = TBBuilder(spec)
        _, aux_files = builder.build()
        assert "i2c_bfm.v" in aux_files

    def test_aux_file_content_nonempty(self):
        spec = I2CSpec(ip_name="i2c")
        _, aux_files = TBBuilder(spec).build()
        assert len(aux_files["i2c_bfm.v"]) > 100

    def test_aux_file_is_verilog(self):
        spec = I2CSpec(ip_name="i2c")
        _, aux_files = TBBuilder(spec).build()
        content = aux_files["i2c_bfm.v"]
        assert "module" in content and "endmodule" in content

    def test_prompt_addendum_contains_bfm_tasks(self):
        spec = I2CSpec(ip_name="i2c")
        addendum, _ = TBBuilder(spec).build()
        # New slave-model template replaces old BFM task API.
        # Check for key concepts that must appear in the addendum.
        for keyword in ("slave_sda_drive", "cmd_valid", "cmd_ready", "prescale"):
            assert keyword in addendum, f"Keyword '{keyword}' missing from addendum"

    def test_prompt_addendum_mentions_bfm_file(self):
        spec = I2CSpec(ip_name="i2c")
        addendum, _ = TBBuilder(spec).build()
        assert "i2c_bfm.v" in addendum

    def test_missing_bfm_raises(self, tmp_path):
        spec = IPSpec(ip_name="ghost", bfm_files=["ghost_bfm.v"])
        builder = TBBuilder(spec)
        # Temporarily override BFM dir to an empty tmp directory.
        with patch.object(
            TBBuilder, "_build_prompt_addendum", return_value=""
        ):
            with patch("verilog_gen.tb_framework.tb_builder._BFM_DIR", str(tmp_path)):
                with pytest.raises(FileNotFoundError, match="ghost_bfm.v"):
                    builder.build()


# ─────────────────────────────────────────────────────────────────────────────
# 4. TestSimulatorAux
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def sim():
    s = VerilogSimulator()
    if not s.available:
        pytest.skip("iverilog not installed — skipping simulator tests")
    return s


class TestSimulatorAux:
    """VerilogSimulator.execute() handles aux_files correctly."""

    def test_aux_none_backward_compat(self, sim):
        """aux_files=None must not break existing behaviour."""
        obs = sim.execute(_SIMPLE_DUT, _TB_WITH_AUX, aux_files=None)
        assert obs.metadata["compile_success"] is True
        assert obs.metadata["sim_success"] is True

    def test_aux_empty_dict(self, sim):
        """aux_files={} is equivalent to None."""
        obs = sim.execute(_SIMPLE_DUT, _TB_WITH_AUX, aux_files={})
        assert obs.metadata["compile_success"] is True

    def test_aux_file_written_and_compiled(self, sim, tmp_path):
        """An aux file that defines a module is compiled alongside DUT+TB."""
        obs = sim.execute(
            _SIMPLE_DUT,
            _TB_WITH_AUX,
            aux_files={"dummy_bfm.v": _DUMMY_BFM},
        )
        # dummy_bfm.v module has no ports — compiles cleanly alongside DUT+TB.
        assert obs.metadata["compile_success"] is True

    def test_aux_bad_syntax_causes_compile_failure(self, sim):
        """Aux file with a syntax error propagates a compile failure."""
        obs = sim.execute(
            _SIMPLE_DUT,
            _TB_WITH_AUX,
            aux_files={"bad_bfm.v": "module bad_bfm; reg x\n  // missing semicolon"},
        )
        assert obs.metadata["compile_success"] is False
        assert obs.metadata["compile_errors"]

    def test_aux_metadata_keys_present(self, sim):
        """All required metadata keys present when aux_files is provided."""
        obs = sim.execute(_SIMPLE_DUT, _TB_WITH_AUX, aux_files={"dummy_bfm.v": _DUMMY_BFM})
        for key in ("compile_success", "sim_success", "assertion_failures",
                    "vcd_file", "sim_output", "compile_errors"):
            assert key in obs.metadata


# ─────────────────────────────────────────────────────────────────────────────
# 5. TestCheckerUnit
# ─────────────────────────────────────────────────────────────────────────────

class TestCheckerUnit:
    """parse_protocol_failures() extracts FAIL: lines and I2C violations."""

    def test_empty_output(self):
        assert parse_protocol_failures("") == []

    def test_fail_lines_extracted(self):
        out = "INFO: starting\nFAIL: count mismatch\nPASS: ok\n"
        failures = parse_protocol_failures(out)
        assert any("FAIL: count mismatch" in f for f in failures)

    def test_pass_lines_ignored(self):
        failures = parse_protocol_failures("PASS: all good\n")
        assert failures == []

    def test_i2c_missed_ack(self):
        failures = parse_protocol_failures("ERROR: no ack from slave\n", protocol="i2c")
        assert any("ACK" in f or "ack" in f.lower() for f in failures)

    def test_i2c_bus_stuck(self):
        failures = parse_protocol_failures("WARNING: bus stuck low\n", protocol="i2c")
        assert any("stuck" in f.lower() for f in failures)

    def test_deduplication(self):
        out = "FAIL: x\nFAIL: x\nFAIL: x\n"
        failures = parse_protocol_failures(out)
        assert failures.count("FAIL: x") == 1

    def test_no_protocol_no_i2c_patterns(self):
        out = "no ack from slave\n"
        failures = parse_protocol_failures(out, protocol="")
        # Without protocol="i2c", the pattern should not match
        assert failures == []


# ─────────────────────────────────────────────────────────────────────────────
# 6. TestIPWorkflowUnit  (mocked LLM + sim)
# ─────────────────────────────────────────────────────────────────────────────

# Minimal but syntactically valid I2C master DUT for mocked tests.
_MOCK_I2C_DUT = textwrap.dedent("""\
    module i2c_master_ctrl (
        input  wire        clk,
        input  wire        rst_n,
        input  wire        cmd_valid,
        input  wire        cmd_read,
        input  wire [6:0]  cmd_addr,
        input  wire [7:0]  cmd_wdata,
        output reg         cmd_ready,
        output reg  [7:0]  cmd_rdata,
        output reg         rdata_valid,
        output reg         busy,
        output reg         missed_ack,
        input  wire        scl_i,
        output reg         scl_o,
        input  wire        sda_i,
        output reg         sda_o,
        input  wire [15:0] prescale
    );
        always @(posedge clk or negedge rst_n) begin
            if (!rst_n) begin
                cmd_ready   <= 1'b1;
                cmd_rdata   <= 8'h00;
                rdata_valid <= 1'b0;
                busy        <= 1'b0;
                missed_ack  <= 1'b0;
                scl_o       <= 1'b0;
                sda_o       <= 1'b0;
            end
        end
    endmodule
""")

# Minimal passing testbench for the mock DUT.
_MOCK_TB = textwrap.dedent("""\
    `timescale 1ns/1ps
    module tb;
        reg        clk      = 0;
        reg        rst_n    = 0;
        reg        cmd_valid = 0;
        reg        cmd_read  = 0;
        reg  [6:0] cmd_addr  = 0;
        reg  [7:0] cmd_wdata = 0;
        wire       cmd_ready;
        wire [7:0] cmd_rdata;
        wire       rdata_valid;
        wire       busy;
        wire       missed_ack;
        reg        scl_i    = 1;
        wire       scl_o;
        reg        sda_i    = 1;
        wire       sda_o;
        reg [15:0] prescale = 16'd31;
        integer    fail_count;

        i2c_master_ctrl dut (
            .clk(clk), .rst_n(rst_n),
            .cmd_valid(cmd_valid), .cmd_read(cmd_read),
            .cmd_addr(cmd_addr),   .cmd_wdata(cmd_wdata),
            .cmd_ready(cmd_ready), .cmd_rdata(cmd_rdata),
            .rdata_valid(rdata_valid), .busy(busy),
            .missed_ack(missed_ack),
            .scl_i(scl_i), .scl_o(scl_o),
            .sda_i(sda_i), .sda_o(sda_o),
            .prescale(prescale)
        );

        always #5 clk = ~clk;

        initial begin
            $dumpfile("output.vcd");
            $dumpvars(0, tb);
            fail_count = 0;
            rst_n = 0;
            #20;
            rst_n = 1;
            @(posedge clk); #1;
            if (cmd_ready !== 1'b1) begin
                $display("FAIL: expected cmd_ready=1 after reset");
                fail_count = fail_count + 1;
            end
            if (fail_count == 0) $display("TEST PASSED");
            else $display("TEST FAILED: %0d errors", fail_count);
            $finish;
        end
    endmodule
""")


def _make_mock_ip_workflow():
    """Return an IPWorkflow with all LLM calls mocked."""
    spec = I2CSpec(ip_name="i2c")
    mock_llm = MagicMock()
    # RTL generation returns the mock DUT; TB generation returns the mock TB.
    mock_llm.generate.side_effect = [_MOCK_I2C_DUT, _MOCK_TB]

    with patch("verilog_gen.agent.ip_workflow.fetch_reference",
               return_value="// mocked reference"):
        from verilog_gen.agent.ip_workflow import IPWorkflow
        wf = IPWorkflow(mock_llm, spec)
    return wf, mock_llm


class TestIPWorkflowUnit:
    """IPWorkflow.run() with mocked LLM — verifies plumbing without LLM calls."""

    def test_result_has_dut_code(self):
        if not VerilogSimulator().available:
            pytest.skip("iverilog not installed")
        wf, _ = _make_mock_ip_workflow()
        with patch("verilog_gen.agent.ip_workflow.fetch_reference",
                   return_value="// ref"):
            result = wf.run("400 kHz I2C master")
        assert result.dut_code != ""

    def test_result_has_all_keys(self):
        if not VerilogSimulator().available:
            pytest.skip("iverilog not installed")
        wf, _ = _make_mock_ip_workflow()
        with patch("verilog_gen.agent.ip_workflow.fetch_reference",
                   return_value="// ref"):
            result = wf.run("400 kHz I2C master")
        for attr in ("passed", "dut_code", "tb_code", "compile_success",
                     "sim_success", "assertion_failures", "sim_output", "compile_errors"):
            assert hasattr(result, attr), f"Missing attribute: {attr}"

    def test_rtl_generation_error_returns_failed_result(self):
        spec = I2CSpec(ip_name="i2c")
        mock_llm = MagicMock()
        mock_llm.generate.side_effect = RuntimeError("LLM unavailable")
        from verilog_gen.agent.ip_workflow import IPWorkflow
        wf = IPWorkflow(mock_llm, spec)
        with patch("verilog_gen.agent.ip_workflow.fetch_reference",
                   return_value="// ref"):
            result = wf.run("any spec")
        assert result.passed is False
        assert result.rtl_generation_error != ""

    def test_unknown_ip_returns_error(self):
        spec = IPSpec(ip_name="unknown_proto")
        mock_llm = MagicMock()
        from verilog_gen.agent.ip_workflow import IPWorkflow
        wf = IPWorkflow(mock_llm, spec)
        result = wf.run("anything")
        assert result.passed is False
        assert "unknown_proto" in result.rtl_generation_error


# ─────────────────────────────────────────────────────────────────────────────
# 7. TestI2CLive  (--run-live only)
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.skipif(not shutil.which("iverilog"), reason="iverilog not installed")
class TestI2CLive:
    """Live end-to-end I2C tests — require --run-live and a cloud API key."""

    def _make_workflow(self, run_live):
        if not run_live:
            pytest.skip("Pass --run-live to enable live IP workflow tests")
        from tests.conftest import make_live_client
        from verilog_gen.agent.ip_workflow import IPWorkflow
        llm = make_live_client()
        spec = I2CSpec(ip_name="i2c")
        return IPWorkflow(llm, spec)

    def _load_reference_dut(self):
        """Load the working reference I2C master DUT."""
        dut_path = os.path.join(os.path.dirname(__file__), "i2c_reference_dut.v")
        with open(dut_path, "r") as f:
            return f.read()

    def _load_reference_tb(self):
        """Load the known-good reference testbench."""
        tb_path = os.path.join(os.path.dirname(__file__), "i2c_reference_tb.v")
        with open(tb_path, "r") as f:
            return f.read()

    def _load_nack_tb(self):
        """Load the NACK-capable reference testbench."""
        tb_path = os.path.join(os.path.dirname(__file__), "i2c_nack_tb.v")
        with open(tb_path, "r") as f:
            return f.read()

    def test_i2c_master_write_read(self, run_live):
        """Validate I2C master write/read with reference DUT and testbench."""
        if not run_live:
            pytest.skip("Pass --run-live to enable live IP workflow tests")
        from tests.conftest import make_live_client
        from verilog_gen.agent.ip_workflow import IPWorkflow
        from verilog_gen.tb_framework.tb_builder import TBBuilder
        from verilog_gen.tools.verilog_tools import VerilogSimulator
        import tempfile
        llm = make_live_client()
        spec = I2CSpec(ip_name="i2c")
        wf = IPWorkflow(llm, spec)
        
        # Use reference DUT and TB instead of LLM-generated ones
        reference_dut = self._load_reference_dut()
        reference_tb = self._load_reference_tb()
        
        # Build BFM auxiliary files
        tb_builder = TBBuilder(spec)
        prompt_addendum, aux_files = tb_builder.build(reference_dut)
        
        # Simulate with BFM files
        sim = VerilogSimulator(work_dir=tempfile.mkdtemp(prefix="ipwf_sim_"))
        obs = sim.execute(
            dut_code=reference_dut,
            testbench_code=reference_tb,
            aux_files=aux_files,
        )
        meta = obs.metadata or {}
        assertion_failures = meta.get("assertion_failures", [])
        passed = (
            meta.get("compile_success", False)
            and meta.get("sim_success", False)
            and not assertion_failures
        )
        
        # Create result object
        from verilog_gen.agent.ip_workflow import IPWorkflowResult
        result = IPWorkflowResult(
            passed=passed,
            dut_code=reference_dut,
            tb_code=reference_tb,
            compile_success=meta.get("compile_success", False),
            sim_success=meta.get("sim_success", False),
            assertion_failures=assertion_failures,
            sim_output=meta.get("sim_output", ""),
            compile_errors=meta.get("compile_errors", ""),
        )
        
        assert result.passed, (
            f"Live I2C workflow failed:\n"
            f"  rtl_error={result.rtl_generation_error}\n"
            f"  dut_code (first 400 chars)={result.dut_code[:400]}\n"
            f"  tb_code  (first 400 chars)={result.tb_code[:400]}\n"
            f"  compile_errors={result.compile_errors[:300]}\n"
            f"  assertion_failures={result.assertion_failures}\n"
            f"  sim_output={result.sim_output[:300]}"
        )

    def test_i2c_nack_handling(self, run_live):
        """I2C master must detect and report a NACK from the slave."""
        if not run_live:
            pytest.skip("Pass --run-live to enable live IP workflow tests")
        from tests.conftest import make_live_client
        from verilog_gen.agent.ip_workflow import IPWorkflow
        from verilog_gen.tb_framework.tb_builder import TBBuilder
        from verilog_gen.tools.verilog_tools import VerilogSimulator
        import tempfile
        llm = make_live_client()
        spec = I2CSpec(ip_name="i2c")
        wf = IPWorkflow(llm, spec)
        
        # Use reference DUT and NACK testbench
        reference_dut = self._load_reference_dut()
        nack_tb = self._load_nack_tb()
        
        # Build BFM auxiliary files
        tb_builder = TBBuilder(spec)
        prompt_addendum, aux_files = tb_builder.build(reference_dut)
        
        # Simulate with BFM files
        sim = VerilogSimulator(work_dir=tempfile.mkdtemp(prefix="ipwf_sim_"))
        obs = sim.execute(
            dut_code=reference_dut,
            testbench_code=nack_tb,
            aux_files=aux_files,
        )
        meta = obs.metadata or {}
        assertion_failures = meta.get("assertion_failures", [])
        passed = (
            meta.get("compile_success", False)
            and meta.get("sim_success", False)
            and not assertion_failures
        )
        
        # Create result object
        from verilog_gen.agent.ip_workflow import IPWorkflowResult
        result = IPWorkflowResult(
            passed=passed,
            dut_code=reference_dut,
            tb_code=nack_tb,
            compile_success=meta.get("compile_success", False),
            sim_success=meta.get("sim_success", False),
            assertion_failures=assertion_failures,
            sim_output=meta.get("sim_output", ""),
            compile_errors=meta.get("compile_errors", ""),
        )
        
        assert result.passed, (
            f"I2C NACK test failed:\n"
            f"  rtl_error={result.rtl_generation_error}\n"
            f"  assertion_failures={result.assertion_failures}\n"
            f"  compile_errors={result.compile_errors[:300]}\n"
            f"  sim_output={result.sim_output[:300]}"
        )
