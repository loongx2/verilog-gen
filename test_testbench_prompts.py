"""
Sanity tests for Task 3 — Testbench generation system prompt and reflexion prompt.

Validates that TESTBENCH_SYSTEM_PROMPT and TESTBENCH_REFLEXION_PROMPT:
  1. Are importable from verilog_gen.prompts.templates
  2. Contain all mandatory structural keywords / boilerplate markers
  3. Interact correctly with ModuleInterface.format_for_prompt()
  4. (Full-workflow) Can be used to produce a working testbench via Ollama
     when the OLLAMA_AVAILABLE environment variable is set.

Run all structural tests (no LLM):
    python -m pytest test_testbench_prompts.py -v -k "not live"

Run including the live LLM round-trip (requires a running Ollama instance):
    python -m pytest test_testbench_prompts.py -v --run-live
"""

import os
import re
import pytest

from verilog_gen.prompts.templates import (
    TESTBENCH_SYSTEM_PROMPT,
    TESTBENCH_REFLEXION_PROMPT,
)
from verilog_gen.tools.module_parser import parse_module, ModuleInterface


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

SIMPLE_COUNTER_V = """\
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

PARAM_FIFO_V = """\
module sync_fifo #(
    parameter DATA_WIDTH = 8,
    parameter DEPTH      = 16
)(
    input  wire                  clk,
    input  wire                  rst_n,
    input  wire                  wr_en,
    input  wire                  rd_en,
    input  wire [DATA_WIDTH-1:0] wr_data,
    output reg  [DATA_WIDTH-1:0] rd_data,
    output wire                  full,
    output wire                  empty
);
endmodule
"""


# ---------------------------------------------------------------------------
# 1. Import sanity
# ---------------------------------------------------------------------------

class TestImport:
    def test_system_prompt_is_str(self):
        assert isinstance(TESTBENCH_SYSTEM_PROMPT, str)

    def test_system_prompt_non_empty(self):
        assert len(TESTBENCH_SYSTEM_PROMPT) > 200

    def test_reflexion_prompt_is_str(self):
        assert isinstance(TESTBENCH_REFLEXION_PROMPT, str)

    def test_reflexion_prompt_non_empty(self):
        assert len(TESTBENCH_REFLEXION_PROMPT) > 200


# ---------------------------------------------------------------------------
# 2. TESTBENCH_SYSTEM_PROMPT — mandatory content checks
# ---------------------------------------------------------------------------

class TestSystemPromptContent:
    """Every item here maps to a concrete boilerplate rule in the prompt."""

    @pytest.mark.parametrize("keyword", [
        "module tb",          # output module name rule
        "fail_count",         # assertion error counter
        "$dumpfile",          # VCD waveform dump
        "$dumpvars",          # VCD scope
        "PASS",               # pass/fail summary
        "FAIL",               # pass/fail summary
        "$finish",            # simulation termination
        "!==",                # case-inequality assertion operator
        "always #5",          # clock generation boilerplate
        "rst_n",              # active-low reset convention
        "named port",         # named connections rule (may be rephrased)
    ])
    def test_contains_keyword(self, keyword: str):
        assert keyword in TESTBENCH_SYSTEM_PROMPT, (
            f"Expected '{keyword}' in TESTBENCH_SYSTEM_PROMPT"
        )

    def test_clock_period_explained(self):
        """Prompt must mention a 10 ns / 100 MHz clock."""
        assert "10 ns" in TESTBENCH_SYSTEM_PROMPT or "100 MHz" in TESTBENCH_SYSTEM_PROMPT

    def test_output_format_section_present(self):
        assert "OUTPUT FORMAT" in TESTBENCH_SYSTEM_PROMPT

    def test_output_format_no_markdown(self):
        """The output-format section must forbid markdown."""
        section = TESTBENCH_SYSTEM_PROMPT.split("OUTPUT FORMAT")[-1]
        assert "markdown" in section.lower() or "no markdown" in section.lower()

    def test_module_tb_output_name(self):
        """The prompt must specify the testbench module is named 'tb'."""
        assert re.search(r"\btb\b", TESTBENCH_SYSTEM_PROMPT)

    def test_input_reg_output_wire_rule(self):
        """Prompt should state DUT inputs → reg, DUT outputs → wire in TB."""
        assert "reg" in TESTBENCH_SYSTEM_PROMPT and "wire" in TESTBENCH_SYSTEM_PROMPT

    def test_numbered_rules_present(self):
        """Ensure at least 4 numbered boilerplate rules exist."""
        matches = re.findall(r"^\s*\d+\.", TESTBENCH_SYSTEM_PROMPT, re.MULTILINE)
        assert len(matches) >= 4, f"Expected ≥4 numbered rules, found {len(matches)}"


# ---------------------------------------------------------------------------
# 3. TESTBENCH_REFLEXION_PROMPT — mandatory content checks
# ---------------------------------------------------------------------------

class TestReflexionPromptContent:

    @pytest.mark.parametrize("pattern_id", [
        "TB-1",   # port mismatch
        "TB-2",   # missing $finish
        "TB-3",   # off-by-one clock
        "TB-4",   # undeclared signal
        "TB-5",   # wrong expected value
    ])
    def test_contains_error_pattern(self, pattern_id: str):
        assert pattern_id in TESTBENCH_REFLEXION_PROMPT, (
            f"Expected error pattern '{pattern_id}' in TESTBENCH_REFLEXION_PROMPT"
        )

    def test_output_format_section_present(self):
        assert "OUTPUT FORMAT" in TESTBENCH_REFLEXION_PROMPT

    def test_module_tb_preserved(self):
        """Reflexion prompt must insist the module name stays 'tb'."""
        assert "tb" in TESTBENCH_REFLEXION_PROMPT

    def test_fail_count_preserved(self):
        assert "fail_count" in TESTBENCH_REFLEXION_PROMPT

    def test_finish_preserved(self):
        assert "$finish" in TESTBENCH_REFLEXION_PROMPT

    def test_no_dut_port_modification(self):
        """Prompt must forbid changing DUT port list."""
        text = TESTBENCH_REFLEXION_PROMPT.lower()
        assert "never change" in text or "do not change" in text or "never modify" in text

    def test_numbered_patterns(self):
        """At least 5 TB-N patterns must be present."""
        matches = re.findall(r"PATTERN TB-\d+", TESTBENCH_REFLEXION_PROMPT)
        assert len(matches) >= 5, f"Expected ≥5 TB patterns, found {len(matches)}"


# ---------------------------------------------------------------------------
# 4. Prompt + ModuleInterface interaction (no LLM)
# ---------------------------------------------------------------------------

class TestPromptWithModuleInterface:
    """Ensure that format_for_prompt() output slots naturally into the prompts."""

    def test_counter_interface_embedded_in_prompt_context(self):
        mi = parse_module(SIMPLE_COUNTER_V)
        formatted = mi.format_for_prompt()
        # The formatted block should mention every port
        for port in mi.ports:
            assert port.name in formatted, f"Port '{port.name}' missing from formatted output"
        # Can be embedded in a prompt without error
        prompt = (
            f"DUT INTERFACE:\n{formatted}\n\n"
            f"SPECIFICATION: 4-bit up counter with synchronous enable and overflow.\n\n"
            f"Generate a self-checking testbench following the rules above."
        )
        assert len(prompt) > 50

    def test_fifo_interface_embedded_in_prompt_context(self):
        mi = parse_module(PARAM_FIFO_V)
        formatted = mi.format_for_prompt()
        assert "DATA_WIDTH" in formatted
        assert "wr_data" in formatted
        assert "rd_data" in formatted

    def test_clock_detection(self):
        mi = parse_module(SIMPLE_COUNTER_V)
        assert mi.has_clock()
        assert mi.clock_name() == "clk"

    def test_reset_detection(self):
        mi = parse_module(SIMPLE_COUNTER_V)
        assert mi.has_reset()
        assert mi.reset_name() == "rst_n"

    def test_inputs_outputs_split(self):
        mi = parse_module(SIMPLE_COUNTER_V)
        input_names = {p.name for p in mi.inputs()}
        output_names = {p.name for p in mi.outputs()}
        assert {"clk", "rst_n", "enable"} == input_names
        assert {"count", "overflow"} == output_names


# ---------------------------------------------------------------------------
# 5. Live LLM round-trip (skipped unless --run-live is passed)
# ---------------------------------------------------------------------------
# pytest_addoption must live in conftest.py — see conftest.py at project root.

@pytest.fixture
def run_live(request):
    return request.config.getoption("--run-live", default=False)


@pytest.mark.usefixtures("run_live")
class TestLiveRoundTrip:
    """Full-workflow: prompt → Ollama → generated testbench → syntactic validation."""

    def test_generate_testbench_for_counter(self, run_live):
        if not run_live:
            pytest.skip("Pass --run-live to enable live LLM tests")

        try:
            from verilog_gen.agent.ollama_client import OllamaClient
        except ImportError:
            pytest.skip("OllamaClient not available")

        client = OllamaClient()
        mi = parse_module(SIMPLE_COUNTER_V)
        formatted = mi.format_for_prompt()

        user_prompt = (
            f"DUT INTERFACE:\n{formatted}\n\n"
            f"DUT CODE:\n{SIMPLE_COUNTER_V}\n\n"
            f"SPECIFICATION: 4-bit synchronous up-counter. "
            f"'enable' gates counting. 'overflow' pulses for one cycle when "
            f"count wraps from 15 to 0. Active-low synchronous reset sets count=0.\n\n"
            f"Generate a self-checking testbench following the rules above."
        )

        result = client.generate(
            prompt=user_prompt,
            system=TESTBENCH_SYSTEM_PROMPT,
        )

        assert isinstance(result, str), "Expected string output from LLM"
        assert len(result) > 50, "Generated testbench too short"

        # Structural checks on generated output
        assert "module tb" in result, "Testbench must start with 'module tb'"
        assert "endmodule" in result, "Testbench must end with 'endmodule'"
        assert "fail_count" in result, "Testbench must track fail_count"
        assert "$finish" in result, "Testbench must call $finish"
        assert "up_counter_4bit" in result, "Testbench must instantiate the DUT"

        # Named port connections
        assert ".clk(" in result, "Testbench must use named port .clk("
        assert ".rst_n(" in result, "Testbench must use named port .rst_n("
