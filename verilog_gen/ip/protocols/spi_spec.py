"""
SPI (Serial Peripheral Interface) IP specification.

Supports standard (1-bit), dual (2-bit), quad (4-bit), and octal (8-bit)
data modes. Provides a `SPISpec` dataclass that registers itself into
`ip_registry["spi"]`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

from verilog_gen.ip.catalog import IPSpec, ip_registry

# ─────────────────────────────────────────────────────────────────────────────
# BFM API — instructions the LLM must follow when writing an SPI testbench
# ─────────────────────────────────────────────────────────────────────────────

_SPI_BFM_API = """\
TESTBENCH REQUIREMENTS for SPI master controller:

The DUT (`spi_master_ctrl`) is the SPI MASTER. The testbench models the SPI SLAVE.

SIGNAL WIRING (standard mode, bus_width=1):
  - `mosi` (DUT output): connect to `slave_mosi` (TB input)
  - `miso` (DUT input):  connect to `slave_miso` (TB output)
  - `sck`  (DUT output): connect directly (slave samples on edge)
  - `cs_n` (DUT output): connect to `slave_cs_n` (TB input, active-low)

QUAD MODE (bus_width=4):
  - `io[3:0]` replaces mosi/miso; DUT drives io[0] for TX, slave drives io[1] for RX
  - Use bidirectional wiring: assign io_pad = (io_oe ? io_out : 1'bz);
  - TB models slave with `slave_io_drv` and `slave_io_oe`

OCTAL MODE (bus_width=8):
  - `io[7:0]` replaces mosi/miso; similar bidirectional wiring as quad
  - DUT drives io[0], io[2], io[4], io[6] for TX; slave drives io[1], io[3], io[5], io[7] for RX

CLOCK POLARITY & PHASE:
  - mode=0: sck idle=0, data sampled on rising edge (CPOL=0, CPHA=0)
  - mode=3: sck idle=1, data sampled on falling edge (CPOL=1, CPHA=1)
  - The testbench should test at least mode 0

SELF-CHECKING TEST PATTERN:
  1. Reset (rst=1) for 20 cycles, then de-assert
  2. Set clock divider for desired SCK frequency
  3. Wait until cmd_ready=1 (master idle)
  4. Assert cs_n, pulse cmd_valid with data, wait for cmd_ready
  5. Slave captures mosi on each SCK edge, returns data on miso
  6. De-assert cs_n after transfer
  7. Verify received byte matches expected

RULES:
  - Use only Verilog-2001 syntax (no logic, no always_ff, no bit type)
  - Use `integer i` declared at module level for any for-loops
  - All bounded while-loops must have a timeout counter
  - Use $display("FAIL: ...") for assertion failures, increment fail_count
  - End with $display("PASS: all tests passed") or FAIL summary, then $finish
"""


@dataclass
class SPISpec(IPSpec):
    """
    Configuration for an SPI master controller.

    Supports standard (1-bit), dual (2-bit), quad (4-bit), and octal (8-bit)
    data bus widths.
    """

    # SPI-specific parameters
    data_bits: int = 8            # Data word width per transfer (default 8)
    clock_freq_khz: int = 10000   # SCK frequency in kHz (default 10 MHz)
    sys_clock_freq_khz: int = 100000  # System clock frequency in kHz (default 100 MHz)
    bus_width: int = 1            # 1=standard, 2=dual, 4=quad, 8=octal
    spi_mode: int = 0             # 0, 1, 2, 3 (CPOL/CPHA combination)
    has_cs: bool = True           # Whether to include chip-select output

    def __post_init__(self):
        if not self.bfm_files:
            self.bfm_files = ["spi_bfm.v"]
        if not self.reference_url:
            # No alexforencich SPI repo; use a simple reference
            self.reference_url = ""
        if not self.tb_bfm_api:
            self.tb_bfm_api = _SPI_BFM_API

    def to_tb_spec(self) -> Dict[str, Any]:
        """Extend base TB spec with SPI-specific parameters."""
        d = super().to_tb_spec()
        d["data_bits"] = str(self.data_bits)
        d["clock_freq_khz"] = str(self.clock_freq_khz)
        d["sys_clock_freq_khz"] = str(self.sys_clock_freq_khz)
        d["bus_width"] = str(self.bus_width)
        d["spi_mode"] = str(self.spi_mode)
        return d


# Register the default SPI spec
_default_spi = SPISpec(
    ip_name="spi",
    bfm_files=["spi_bfm.v"],
    reference_url="",
    tb_bfm_api=_SPI_BFM_API,
)
ip_registry["spi"] = _default_spi
