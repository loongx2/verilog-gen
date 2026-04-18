"""
Sanity tests for Task 5 — TestbenchAgent class.

Validates:
  1. Import and instantiation
  2. generate_testbench() signature and static behaviour (mock LLM)
  3. fix_testbench() signature and static behaviour (mock LLM)
  4. Auto-parsing of module_info when not supplied
  5. ModuleInterface forwarded correctly into the prompt
  6. (Full-workflow, --run-live) Real Ollama call → structurally valid testbench

Run structural tests (no LLM):
    python -m pytest test_testbench_agent.py -v

Run with live Ollama round-trip:
    python -m pytest test_testbench_agent.py -v --run-live
"""

import re
import pytest
from unittest.mock import MagicMock

from verilog_gen.agent.react_engine import ToolRegistry
from verilog_gen.agent.multi_agent import TestbenchAgent
from verilog_gen.tools.module_parser import parse_module, ModuleInterface
from verilog_gen.prompts.templates import (
    TESTBENCH_SYSTEM_PROMPT,
    TESTBENCH_REFLEXION_PROMPT,
)


# ---------------------------------------------------------------------------
# Shared fixtures / constants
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

COUNTER_SPEC = (
    "4-bit synchronous up-counter. 'enable' gates counting. "
    "'overflow' pulses for one cycle when count wraps 15→0. "
    "Active-low reset sets count=0 and overflow=0."
)

MINIMAL_TB = """\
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
    $dumpfile("tb_dump.vcd"); $dumpvars(0, tb);
    @(posedge clk); @(posedge clk); rst_n = 1;
    enable = 1; @(posedge clk);
    if (count !== 4'd1) begin $display("FAIL"); fail_count = fail_count + 1; end
    if (fail_count == 0) $display("PASS: all tests passed");
    else $display("FAIL: %0d test(s) failed", fail_count);
    $finish;
  end
endmodule
"""


def _make_mock_client(return_value: str = MINIMAL_TB) -> MagicMock:
    """Return a mock LLM client whose .generate() returns *return_value*."""
    client = MagicMock()
    client.generate.return_value = return_value
    return client


def _make_agent(client=None) -> TestbenchAgent:
    if client is None:
        client = _make_mock_client()
    return TestbenchAgent(
        llm_client=client,
        tool_registry=ToolRegistry(),
    )


# ---------------------------------------------------------------------------
# 1. Import and instantiation
# ---------------------------------------------------------------------------

class TestInstantiation:
    def test_import_testbench_agent(self):
        from verilog_gen.agent.multi_agent import TestbenchAgent  # noqa: F401

    def test_instantiates_without_error(self):
        agent = _make_agent()
        assert agent is not None

    def test_name_is_testbench(self):
        agent = _make_agent()
        assert agent.name == "Testbench"

    def test_system_prompt_is_testbench_prompt(self):
        agent = _make_agent()
        assert agent.get_system_prompt() is TESTBENCH_SYSTEM_PROMPT

    def test_has_generate_testbench(self):
        agent = _make_agent()
        assert callable(getattr(agent, "generate_testbench", None))

    def test_has_fix_testbench(self):
        agent = _make_agent()
        assert callable(getattr(agent, "fix_testbench", None))


# ---------------------------------------------------------------------------
# 2. generate_testbench() — mock LLM
# ---------------------------------------------------------------------------

class TestGenerateTestbench:

    def test_returns_string(self):
        agent = _make_agent()
        result = agent.generate_testbench(COUNTER_V, COUNTER_SPEC)
        assert isinstance(result, str)

    def test_calls_llm_generate_once(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.generate_testbench(COUNTER_V, COUNTER_SPEC)
        assert client.generate.call_count == 1

    def test_system_prompt_passed_to_llm(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.generate_testbench(COUNTER_V, COUNTER_SPEC)
        _, kwargs = client.generate.call_args
        assert kwargs.get("system") is TESTBENCH_SYSTEM_PROMPT

    def test_dut_code_in_prompt(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.generate_testbench(COUNTER_V, COUNTER_SPEC)
        _, kwargs = client.generate.call_args
        assert "up_counter_4bit" in kwargs.get("prompt", "")

    def test_specification_in_prompt(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.generate_testbench(COUNTER_V, COUNTER_SPEC)
        _, kwargs = client.generate.call_args
        assert "overflow" in kwargs.get("prompt", "")

    def test_with_explicit_module_info(self):
        mi = parse_module(COUNTER_V)
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.generate_testbench(COUNTER_V, COUNTER_SPEC, module_info=mi)
        _, kwargs = client.generate.call_args
        # Interface block should appear in prompt
        assert "Module:" in kwargs.get("prompt", "") or "DUT INTERFACE" in kwargs.get("prompt", "")

    def test_module_info_ports_in_prompt(self):
        mi = parse_module(COUNTER_V)
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.generate_testbench(COUNTER_V, COUNTER_SPEC, module_info=mi)
        _, kwargs = client.generate.call_args
        prompt = kwargs.get("prompt", "")
        for port in mi.ports:
            assert port.name in prompt, f"Port '{port.name}' missing from prompt"

    def test_auto_parse_module_info_when_none(self):
        """Passing module_info=None should still embed port names (auto-parsed)."""
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.generate_testbench(COUNTER_V, COUNTER_SPEC, module_info=None)
        _, kwargs = client.generate.call_args
        prompt = kwargs.get("prompt", "")
        assert "clk" in prompt and "rst_n" in prompt

    def test_graceful_when_parse_fails(self):
        """Malformed DUT should not raise — just omit the interface block."""
        bad_dut = "this is not verilog at all"
        client = _make_mock_client()
        agent = _make_agent(client)
        # Should not raise
        result = agent.generate_testbench(bad_dut, "some spec", module_info=None)
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# 3. fix_testbench() — mock LLM
# ---------------------------------------------------------------------------

class TestFixTestbench:

    def test_returns_string(self):
        agent = _make_agent()
        result = agent.fix_testbench(COUNTER_V, MINIMAL_TB, "error: undeclared net")
        assert isinstance(result, str)

    def test_calls_llm_generate_once(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.fix_testbench(COUNTER_V, MINIMAL_TB, "port mismatch")
        assert client.generate.call_count == 1

    def test_reflexion_system_prompt_used(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.fix_testbench(COUNTER_V, MINIMAL_TB, "port mismatch")
        _, kwargs = client.generate.call_args
        assert kwargs.get("system") is TESTBENCH_REFLEXION_PROMPT

    def test_error_info_in_prompt(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.fix_testbench(COUNTER_V, MINIMAL_TB, "UNIQUE_ERROR_MARKER_XYZ")
        _, kwargs = client.generate.call_args
        assert "UNIQUE_ERROR_MARKER_XYZ" in kwargs.get("prompt", "")

    def test_broken_tb_in_prompt(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.fix_testbench(COUNTER_V, MINIMAL_TB, "some error")
        _, kwargs = client.generate.call_args
        assert "fail_count" in kwargs.get("prompt", "")

    def test_dut_code_in_fix_prompt(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.fix_testbench(COUNTER_V, MINIMAL_TB, "some error")
        _, kwargs = client.generate.call_args
        assert "up_counter_4bit" in kwargs.get("prompt", "")

    def test_module_info_embedded_in_fix_prompt(self):
        mi = parse_module(COUNTER_V)
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.fix_testbench(COUNTER_V, MINIMAL_TB, "some error", module_info=mi)
        _, kwargs = client.generate.call_args
        prompt = kwargs.get("prompt", "")
        assert "enable" in prompt  # port from interface block

    def test_auto_parse_in_fix_when_none(self):
        client = _make_mock_client()
        agent = _make_agent(client)
        agent.fix_testbench(COUNTER_V, MINIMAL_TB, "err", module_info=None)
        _, kwargs = client.generate.call_args
        assert "rst_n" in kwargs.get("prompt", "")


# ---------------------------------------------------------------------------
# 4. generate_testbench + fix_testbench interaction (mock)
# ---------------------------------------------------------------------------

class TestGenerateThenFix:
    def test_two_step_workflow(self):
        """Simulate: generate broken TB → fix it."""
        broken = "module tb; endmodule  // intentionally incomplete"
        fixed = MINIMAL_TB

        client = MagicMock()
        client.generate.side_effect = [broken, fixed]
        agent = _make_agent(client)

        tb = agent.generate_testbench(COUNTER_V, COUNTER_SPEC)
        assert tb == broken

        repaired = agent.fix_testbench(COUNTER_V, tb, "missing $finish")
        assert repaired == fixed
        assert client.generate.call_count == 2


# ---------------------------------------------------------------------------
# 5. Live LLM round-trip (--run-live)
# ---------------------------------------------------------------------------

@pytest.mark.usefixtures("run_live")
class TestLiveRoundTrip:

    def test_generate_testbench_counter_live(self, run_live):
        if not run_live:
            pytest.skip("Pass --run-live to enable live LLM tests")

        try:
            from verilog_gen.agent.ollama_client import OllamaClient
        except ImportError:
            pytest.skip("OllamaClient not available")

        client = OllamaClient()
        mi = parse_module(COUNTER_V)
        agent = TestbenchAgent(llm_client=client, tool_registry=ToolRegistry())

        result = agent.generate_testbench(COUNTER_V, COUNTER_SPEC, module_info=mi)

        assert isinstance(result, str) and len(result) > 50
        assert "module tb" in result,      "Must start with 'module tb'"
        assert "endmodule" in result,      "Must end with 'endmodule'"
        assert "fail_count" in result,     "Must track fail_count"
        assert "$finish" in result,        "Must call $finish"
        assert "up_counter_4bit" in result, "Must instantiate the DUT"
        assert ".clk(" in result,          "Must use named port .clk("
        assert ".rst_n(" in result,        "Must use named port .rst_n("

    def test_fix_testbench_counter_live(self, run_live):
        if not run_live:
            pytest.skip("Pass --run-live to enable live LLM tests")

        try:
            from verilog_gen.agent.ollama_client import OllamaClient
        except ImportError:
            pytest.skip("OllamaClient not available")

        client = OllamaClient()
        mi = parse_module(COUNTER_V)
        agent = TestbenchAgent(llm_client=client, tool_registry=ToolRegistry())

        broken_tb = """\
module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  up_counter_4bit dut (.clk(clk));  // missing ports, no $finish
  initial begin
    #100;
  end
endmodule
"""
        error = (
            "tb.v:4: port 'rst_n' of module 'up_counter_4bit' is not connected\n"
            "tb.v:4: port 'enable' is not connected\n"
            "WARNING: simulation ran forever (no $finish)"
        )

        result = agent.fix_testbench(COUNTER_V, broken_tb, error, module_info=mi)

        assert isinstance(result, str) and len(result) > 50
        assert "module tb" in result
        assert "endmodule" in result
        assert "$finish" in result,     "Reflexion must add $finish"
        assert "rst_n" in result,       "Reflexion must wire missing rst_n port"
