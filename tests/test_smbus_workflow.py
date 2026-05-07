"""
Live tests for SMBus workflow.

Run: python -m pytest tests/test_smbus_workflow.py -v --run-live
"""
import os
import shutil
import tempfile
import pytest

from verilog_gen.ip.protocols.smbus_spec import SMBusSpec
from verilog_gen.ip.catalog import ip_registry


@pytest.fixture(scope="module")
def run_live(request):
    return request.config.getoption("--run-live", default=False)


@pytest.fixture
def _load_smbus_dut():
    dut_path = os.path.join(os.path.dirname(__file__), "smbus_reference_dut.v")
    with open(dut_path, "r") as f:
        return f.read()


@pytest.fixture
def _load_smbus_tb():
    tb_path = os.path.join(os.path.dirname(__file__), "smbus_reference_tb.v")
    with open(tb_path, "r") as f:
        return f.read()


@pytest.mark.skipif(not shutil.which("iverilog"), reason="iverilog not installed")
class TestSMBusLive:
    """Live SMBus tests with reference DUT and testbench."""

    def test_smbus_transfer(self, run_live, _load_smbus_dut, _load_smbus_tb):
        """SMBus master transfer: verify address phase, ACK, timeout, and PEC."""
        if not run_live:
            pytest.skip("Pass --run-live to enable live tests")

        from verilog_gen.tools.verilog_tools import VerilogSimulator
        from verilog_gen.tb_framework.tb_builder import TBBuilder

        dut_code = _load_smbus_dut
        tb_code = _load_smbus_tb

        spec = SMBusSpec(ip_name="smbus")
        tb_builder = TBBuilder(spec)
        _, aux_files = tb_builder.build(dut_code)

        sim = VerilogSimulator(work_dir=tempfile.mkdtemp(prefix="smbuswf_sim_"))
        obs = sim.execute(
            dut_code=dut_code,
            testbench_code=tb_code,
            aux_files=aux_files,
        )
        meta = obs.metadata or {}
        assertion_failures = meta.get("assertion_failures", [])
        passed = (
            meta.get("compile_success", False)
            and meta.get("sim_success", False)
            and not assertion_failures
        )

        assert passed, (
            f"Live SMBus test failed:\n"
            f"  compile_errors={meta.get('compile_errors', '')[:200]}\n"
            f"  assertion_failures={assertion_failures}\n"
            f"  sim_output={meta.get('sim_output', '')[:300]}"
        )
