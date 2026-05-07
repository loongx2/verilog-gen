"""
UART (Universal Asynchronous Receiver-Transmitter) IP specification.

Provides a `UARTSpec` dataclass that registers itself into `ip_registry["uart"]`.
The UART IP generates a Verilog-2001 UART-to-AXI-Stream controller based on
alexforencich/verilog-uart.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

from verilog_gen.ip.catalog import IPSpec, ip_registry

# ─────────────────────────────────────────────────────────────────────────────
# BFM API — instructions the LLM must follow when writing a UART testbench
# ─────────────────────────────────────────────────────────────────────────────

_UART_BFM_API = """\
TESTBENCH REQUIREMENTS for UART master controller:

The DUT (`uart_ctrl`) is the UART TRANSCEIVER. The testbench models the loopback or \
external UART device.

SIGNAL WIRING:
  - `rxd` (DUT input): connect to `tb_txd` (TB output)
  - `txd` (DUT output): connect to `tb_rxd` (TB input)
  - Loopback test: wire tb_txd → rxd and txd → tb_rxd so the DUT talks to itself.

AXI-STREAM INTERFACE:
  - TX: drive s_axis_tdata + s_axis_tvalid, wait for s_axis_tready
  - RX: monitor m_axis_tvalid + read m_axis_tdata, assert m_axis_tready

PRESCALE CALCULATION:
  - prescale = Fclk / (baud_rate * 8)
  - Example: 100 MHz clk, 115200 baud → prescale = 100_000_000 / (115200 * 8) ≈ 108

TIMING:
  - UART bit duration = 1/baud_rate seconds
  - At 100 MHz clock and 115200 baud, each bit ≈ 108 clock cycles
  - Use `prescale` input to configure baud rate

SELF-CHECKING TEST PATTERN:
  1. Reset (rst=1) for 20 cycles, then de-assert
  2. Set prescale for desired baud rate
  3. Wait until tx_busy=0 and rx_busy=0
  4. TX a byte: set s_axis_tdata=8'h55, s_axis_tvalid=1, wait for s_axis_tready=1
  5. Wait for rx data: poll m_axis_tvalid=1, then assert m_axis_tready=1
  6. Compare received byte with sent byte
  7. Repeat with different patterns (0x00, 0xFF, 0xAA, 0x55)

RULES:
  - Use only Verilog-2001 syntax (no logic, no always_ff, no bit type)
  - Use `integer i` declared at module level for any for-loops
  - All bounded while-loops must have a timeout counter
  - Use $display("FAIL: ...") for assertion failures, increment fail_count
  - End with $display("PASS: all tests passed") or FAIL summary, then $finish
"""


@dataclass
class UARTSpec(IPSpec):
    """
    Configuration for a UART transceiver controller.

    Based on alexforencich/verilog-uart (MIT licensed).
    Supports configurable data width, baud rate, parity, and flow control.
    """

    # UART-specific parameters
    data_bits: int = 8           # Data word width (typically 5-9, default 8)
    baud_rate: int = 115200      # Baud rate (9600, 19200, 115200, etc.)
    clock_freq_khz: int = 100000 # Clock frequency in kHz (100 MHz default)
    has_parity: bool = False     # Whether to include parity generation/checking
    has_flow_control: bool = False  # RTS/CTS hardware flow control

    def __post_init__(self):
        if not self.bfm_files:
            self.bfm_files = ["uart_bfm.v"]
        if not self.reference_url:
            self.reference_url = (
                "https://raw.githubusercontent.com/alexforencich/verilog-uart/"
                "master/rtl/uart.v"
            )
        if not self.tb_bfm_api:
            self.tb_bfm_api = _UART_BFM_API

    def to_tb_spec(self) -> Dict[str, Any]:
        """Extend base TB spec with UART-specific parameters."""
        d = super().to_tb_spec()
        d["data_bits"] = str(self.data_bits)
        d["baud_rate"] = str(self.baud_rate)
        d["clock_freq_khz"] = str(self.clock_freq_khz)
        d["has_parity"] = str(self.has_parity)
        return d


# Register the default UART spec
_default_uart = UARTSpec(
    ip_name="uart",
    bfm_files=["uart_bfm.v"],
    reference_url="https://raw.githubusercontent.com/alexforencich/verilog-uart/master/rtl/uart.v",
    tb_bfm_api=_UART_BFM_API,
)
ip_registry["uart"] = _default_uart
