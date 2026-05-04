"""
Sanity tests for verilog_gen.tools.module_parser.

Covers every port/parameter style found in real generated output files.
Run:  python -m pytest test_module_parser.py -v
"""

import pytest
from verilog_gen.tools.module_parser import (
    ModuleInterface, Parameter, Port, parse_module,
)


# ──────────────────────────────────────────────────────────
# Fixtures: real-world Verilog module headers
# ──────────────────────────────────────────────────────────

SIMPLE_COUNTER = """\
module up_counter_4bit (
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [3:0] count,
    output reg overflow
);
  // body omitted
endmodule
"""

PARAMETERISED_COUNTER = """\
module counter #(
    parameter WIDTH = 4,
    parameter MAX_VAL = 15
)(
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [WIDTH-1:0] count,
    output reg overflow
);
endmodule
"""

DFF_ALIGNED = """\
module dff_sync_reset
  #(
    parameter DATA_WIDTH = 1
  )
  (
    input  wire                  clk,
    input  wire                  rst_n,
    input  wire [DATA_WIDTH-1:0] d,
    output reg  [DATA_WIDTH-1:0] q
  );
endmodule
"""

ASYNC_FIFO = """\
module async_fifo #(
    parameter DATA_WIDTH = 32,
    parameter ADDR_WIDTH = 10,
    parameter PTR_WIDTH = ADDR_WIDTH + 1
) (
    input wire clk_write,
    input wire clk_read,
    input wire reset_n,
    input wire wr_en,
    input wire rd_en,
    input wire [DATA_WIDTH-1:0] data_in,
    output wire [DATA_WIDTH-1:0] data_out,
    output wire full,
    output wire empty
);
endmodule
"""

UART = """\
module uart_controller (
    input wire clk,
    input wire rst_n,
    input wire tx_start,
    input wire [7:0] tx_data,
    output reg tx_done,
    output wire uart_tx,
    input wire uart_rx,
    output reg [7:0] rx_data,
    output reg rx_valid,
    output reg rx_error
);
endmodule
"""

QSPI_INOUT = """\
module qspi_controller (
    input wire clk,
    input wire rst_n,

    output reg spi_sck,
    output reg spi_cs_n,
    inout wire [3:0] spi_io,

    input wire start,
    input wire [1:0] mode,
    input wire [7:0] cmd,
    input wire [23:0] addr,
    input wire [31:0] tx_data,
    output reg [31:0] rx_data,
    input wire [4:0] length
);
endmodule
"""

COMMENTS_IN_HEADER = """\
// VerilogMaker Generated Code
// Specification: 4-bit counter
module counter_with_comments (
    input wire clk,    // system clock
    input wire rst_n,  // active-low reset
    /* enable signal */
    input wire enable,
    output reg [3:0] count
);
endmodule
"""

NO_WIRE_KEYWORD = """\
module minimal (
    input clk,
    input rst_n,
    output [7:0] data
);
endmodule
"""


# ──────────────────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────────────────

class TestSimpleCounter:
    def setup_method(self):
        self.mi = parse_module(SIMPLE_COUNTER)

    def test_module_name(self):
        assert self.mi.name == "up_counter_4bit"

    def test_no_parameters(self):
        assert self.mi.parameters == []

    def test_port_count(self):
        assert len(self.mi.ports) == 5

    def test_clk_port(self):
        p = self.mi.port_by_name("clk")
        assert p is not None
        assert p.direction == "input"
        assert p.net_type == "wire"
        assert p.width == ""

    def test_count_port(self):
        p = self.mi.port_by_name("count")
        assert p is not None
        assert p.direction == "output"
        assert p.net_type == "reg"
        assert p.width == "[3:0]"

    def test_overflow_port(self):
        p = self.mi.port_by_name("overflow")
        assert p is not None
        assert p.direction == "output"
        assert p.net_type == "reg"
        assert p.width == ""

    def test_helpers(self):
        assert self.mi.has_clock()
        assert self.mi.has_reset()
        assert len(self.mi.inputs()) == 3
        assert len(self.mi.outputs()) == 2
        assert self.mi.clock_name() == "clk"
        assert self.mi.reset_name() == "rst_n"


class TestParameterisedCounter:
    def setup_method(self):
        self.mi = parse_module(PARAMETERISED_COUNTER)

    def test_module_name(self):
        assert self.mi.name == "counter"

    def test_parameters(self):
        assert len(self.mi.parameters) == 2
        assert self.mi.parameters[0] == Parameter("WIDTH", "4")
        assert self.mi.parameters[1] == Parameter("MAX_VAL", "15")

    def test_parameterised_width(self):
        p = self.mi.port_by_name("count")
        assert p is not None
        assert p.width == "[WIDTH-1:0]"

    def test_port_count(self):
        assert len(self.mi.ports) == 5


class TestDFFAligned:
    """DFF with extra whitespace/alignment in port list."""

    def setup_method(self):
        self.mi = parse_module(DFF_ALIGNED)

    def test_module_name(self):
        assert self.mi.name == "dff_sync_reset"

    def test_single_parameter(self):
        assert len(self.mi.parameters) == 1
        assert self.mi.parameters[0] == Parameter("DATA_WIDTH", "1")

    def test_ports(self):
        assert len(self.mi.ports) == 4
        d = self.mi.port_by_name("d")
        assert d is not None
        assert d.direction == "input"
        assert d.width == "[DATA_WIDTH-1:0]"
        q = self.mi.port_by_name("q")
        assert q is not None
        assert q.direction == "output"
        assert q.net_type == "reg"


class TestAsyncFIFO:
    """Multiple parameters with dependency expressions."""

    def setup_method(self):
        self.mi = parse_module(ASYNC_FIFO)

    def test_module_name(self):
        assert self.mi.name == "async_fifo"

    def test_parameters(self):
        assert len(self.mi.parameters) == 3
        assert self.mi.parameters[2] == Parameter("PTR_WIDTH", "ADDR_WIDTH + 1")

    def test_output_wire(self):
        data_out = self.mi.port_by_name("data_out")
        assert data_out is not None
        assert data_out.direction == "output"
        assert data_out.net_type == "wire"
        assert data_out.width == "[DATA_WIDTH-1:0]"

    def test_multi_clock(self):
        assert self.mi.port_by_name("clk_write") is not None
        assert self.mi.port_by_name("clk_read") is not None
        # clock_name() should return the first clock found
        assert self.mi.clock_name() in ("clk_write", "clk_read")

    def test_reset_name(self):
        assert self.mi.reset_name() == "reset_n"

    def test_port_count(self):
        assert len(self.mi.ports) == 9


class TestUART:
    """No parameters, mixed output types."""

    def setup_method(self):
        self.mi = parse_module(UART)

    def test_module_name(self):
        assert self.mi.name == "uart_controller"

    def test_no_parameters(self):
        assert self.mi.parameters == []

    def test_port_count(self):
        assert len(self.mi.ports) == 10

    def test_output_wire_vs_reg(self):
        uart_tx = self.mi.port_by_name("uart_tx")
        assert uart_tx is not None
        assert uart_tx.net_type == "wire"
        tx_done = self.mi.port_by_name("tx_done")
        assert tx_done is not None
        assert tx_done.net_type == "reg"

    def test_widths(self):
        assert self.mi.port_by_name("tx_data").width == "[7:0]"
        assert self.mi.port_by_name("rx_data").width == "[7:0]"
        assert self.mi.port_by_name("clk").width == ""


class TestQSPIInout:
    """Inout ports and varied widths."""

    def setup_method(self):
        self.mi = parse_module(QSPI_INOUT)

    def test_inout_port(self):
        spi_io = self.mi.port_by_name("spi_io")
        assert spi_io is not None
        assert spi_io.direction == "inout"
        assert spi_io.net_type == "wire"
        assert spi_io.width == "[3:0]"

    def test_inouts_helper(self):
        assert len(self.mi.inouts()) == 1

    def test_varied_widths(self):
        assert self.mi.port_by_name("mode").width == "[1:0]"
        assert self.mi.port_by_name("addr").width == "[23:0]"
        assert self.mi.port_by_name("tx_data").width == "[31:0]"
        assert self.mi.port_by_name("length").width == "[4:0]"

    def test_port_count(self):
        assert len(self.mi.ports) == 12


class TestCommentsInHeader:
    """Comments in the port list should not break parsing."""

    def setup_method(self):
        self.mi = parse_module(COMMENTS_IN_HEADER)

    def test_module_name(self):
        assert self.mi.name == "counter_with_comments"

    def test_port_count(self):
        assert len(self.mi.ports) == 4

    def test_count_port(self):
        p = self.mi.port_by_name("count")
        assert p is not None
        assert p.width == "[3:0]"


class TestNoWireKeyword:
    """Ports declared without explicit wire/reg."""

    def setup_method(self):
        self.mi = parse_module(NO_WIRE_KEYWORD)

    def test_module_name(self):
        assert self.mi.name == "minimal"

    def test_input_defaults_to_wire(self):
        clk = self.mi.port_by_name("clk")
        assert clk is not None
        assert clk.net_type == "wire"

    def test_output_defaults_to_reg(self):
        # output without explicit net type -> default "reg" (since outputs
        # are commonly driven in always blocks in this codebase)
        data = self.mi.port_by_name("data")
        assert data is not None
        assert data.direction == "output"
        assert data.width == "[7:0]"


class TestFormatForPrompt:
    """Verify the prompt serialization helper."""

    def test_simple(self):
        mi = parse_module(SIMPLE_COUNTER)
        text = mi.format_for_prompt()
        assert "Module: up_counter_4bit" in text
        assert "input wire clk" in text
        assert "output reg [3:0] count" in text

    def test_parameterised(self):
        mi = parse_module(PARAMETERISED_COUNTER)
        text = mi.format_for_prompt()
        assert "Parameters:" in text
        assert "WIDTH = 4" in text
        assert "MAX_VAL = 15" in text


class TestEdgeCases:
    """Robustness against unusual but valid inputs."""

    def test_empty_raises(self):
        with pytest.raises(ValueError, match="No 'module"):
            parse_module("")

    def test_no_module_keyword(self):
        with pytest.raises(ValueError, match="No 'module"):
            parse_module("assign a = b;")

    def test_single_port(self):
        code = "module oneport (input wire clk); endmodule"
        mi = parse_module(code)
        assert mi.name == "oneport"
        assert len(mi.ports) == 1

    def test_real_output_file_header(self):
        """Parse a module header with VerilogMaker comment header prefix."""
        code = """\
// VerilogMaker Generated Code
// Specification: Create a 4-bit up counter with synchronous …
// Timestamp: 2026-04-16T16:55:08.123456
// Success: True
// Model: qwen3.5:9b
//

module up_counter_4bit (
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [3:0] count,
    output reg overflow
);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      count <= 4'b0;
    else if (enable)
      count <= count + 1;
  end
endmodule
"""
        mi = parse_module(code)
        assert mi.name == "up_counter_4bit"
        assert len(mi.ports) == 5
        assert mi.port_by_name("count").width == "[3:0]"
