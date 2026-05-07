"""
I3C (Improved Inter-Integrated Circuit) IP specification.

I3C is a successor to I2C, supporting higher speeds (up to 12.5 MHz),
push-pull mode, in-band interrupts, and HDR modes.
Provides an `I3CSpec` dataclass registered as `ip_registry["i3c"]`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

from verilog_gen.ip.catalog import IPSpec, ip_registry

_I3C_BFM_API = """\
TESTBENCH REQUIREMENTS for I3C master controller:

The DUT (`i3c_master_ctrl`) is the I3C MASTER. The testbench models the I3C SLAVE.

SIGNAL WIRING:
  - `scl` (DUT output): open-drain with pull-up; connect to `slave_scl`
  - `sda` (DUT bidirectional): open-drain + push-pull; connect to `slave_sda`
  - Use `sda_oe` from DUT to model direction: when sda_oe=1, DUT drives; when 0, slave drives
  - Pull-ups: assign scl = (scl_oe || slave_scl_oe) ? 1'b0 : 1'b1;
  - assign sda = (sda_oe && !push_pull) ? 1'b0 : (slave_sda_drv ? slave_sda_val : 1'b1);

I3C vs I2C DIFFERENCES:
  - I3C supports push-pull for higher speed (no pull-up delay)
  - I3C has In-Band Interrupt (IBI): slave can request attention without polling
  - I3C uses Dynamic Address Assignment (DAA) for bus enumeration
  - I3C HDR modes: DDR, TSL, TSP for specialized data rates

SELF-CHECKING TEST PATTERN:
  1. Reset (rst=1) for 20 cycles, then de-assert
  2. Set prescale for desired SCL frequency
  3. Wait for cmd_ready=1
  4. Send a write command with address + data
  5. Slave ACKs, captures data on SDA
  6. Wait for cmd_ready, verify transaction complete
  7. Test IBI: slave asserts IBI, master handles it

RULES:
  - Use only Verilog-2001 syntax
  - Use `integer i` at module level for loops
  - All while-loops must have timeout counters
  - $display("FAIL: ...") for failures, $finish at end
"""


@dataclass
class I3CSpec(IPSpec):
    """
    Configuration for an I3C master controller.

    I3C supports open-drain (compatible with I2C) and push-pull modes.
    No open-source reference RTL exists; spec is based on MIPI I3C v1.1.
    """

    # I3C-specific parameters
    address_bits: int = 7         # Dynamic address (7-bit)
    data_bits: int = 8            # Data word width
    clock_freq_khz: int = 1000    # SCL frequency in kHz (up to 12500 for HDR)
    has_ibi: bool = True          # In-band interrupt support
    has_daa: bool = True          # Dynamic address assignment
    has_hdr: bool = False         # High Data Rate modes (DDR, TSL, TSP)

    def __post_init__(self):
        if not self.bfm_files:
            self.bfm_files = ["i3c_bfm.v"]
        # No open-source I3C Verilog reference
        self.reference_url = ""
        if not self.tb_bfm_api:
            self.tb_bfm_api = _I3C_BFM_API

    def to_tb_spec(self) -> Dict[str, Any]:
        d = super().to_tb_spec()
        d["address_bits"] = str(self.address_bits)
        d["data_bits"] = str(self.data_bits)
        d["clock_freq_khz"] = str(self.clock_freq_khz)
        d["has_ibi"] = str(self.has_ibi)
        return d


# Register default I3C spec
_default_i3c = I3CSpec(
    ip_name="i3c",
    bfm_files=["i3c_bfm.v"],
    tb_bfm_api=_I3C_BFM_API,
)
ip_registry["i3c"] = _default_i3c
