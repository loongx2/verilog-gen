"""
SMBus (System Management Bus) IP specification.

SMBus is a subset of I2C with stricter timing, packet error checking (PEC),
and timeout requirements. Provides an `SMBusSpec` dataclass registered as
`ip_registry["smbus"]`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

from verilog_gen.ip.catalog import IPSpec, ip_registry

_SMBUS_BFM_API = """\
TESTBENCH REQUIREMENTS for SMBus master controller:

The DUT (`smbus_master_ctrl`) is the SMBus MASTER. The testbench models the SMBus SLAVE.

SIGNAL WIRING: (same as I2C)
  - `scl` (DUT output): open-drain with pull-up
  - `sda` (DUT bidirectional): open-drain with pull-up
  - Use slave_sda_drive to model slave response

SMBus vs I2C DIFFERENCES:
  - SMBus has a timeout: if SCL is held low >35ms, master must abort
  - SMBus uses PEC (Packet Error Checking): CRC-8 byte appended to transactions
  - SMBus has ALERT protocol: slave pulls SDA low to request attention
  - SMBus clock range: 10-100 kHz (standard) or up to 400 kHz (fast)

SELF-CHECKING TEST PATTERN:
  1. Reset (rst_n=0) for 20 cycles, then de-assert
  2. Set prescale for 100 kHz SMBus clock
  3. Wait for cmd_ready=1
  4. Send write command with address + data + PEC
  5. Slave ACKs each byte, including PEC
  6. Verify PEC calculated correctly
  7. Test timeout: slave holds SCL low, master aborts after timeout

RULES:
  - Use only Verilog-2001 syntax
  - Use `integer i` at module level for loops
  - All while-loops must have timeout counters
  - $display("FAIL: ...") for failures, $finish at end
"""


@dataclass
class SMBusSpec(IPSpec):
    """
    Configuration for an SMBus master controller.

    SMBus is derived from I2C with additional requirements:
    - Timeout detection (35ms maximum SCL low time)
    - PEC (Packet Error Checking) using CRC-8
    - ALERT response protocol
    """

    # SMBus-specific parameters
    address_bits: int = 7         # 7-bit addressing (same as I2C)
    data_bits: int = 8            # Data word width
    clock_freq_khz: int = 100     # SMBus clock: 10, 100, or 400 kHz
    has_pec: bool = True          # Packet Error Checking (CRC-8)
    has_timeout: bool = True      # Timeout detection (35ms SCL low limit)
    has_alert: bool = True        # SMBus ALERT response protocol

    def __post_init__(self):
        if not self.bfm_files:
            self.bfm_files = ["smbus_bfm.v"]
        # No separate open-source SMBus reference (I2C-based)
        self.reference_url = ""
        if not self.tb_bfm_api:
            self.tb_bfm_api = _SMBUS_BFM_API

    def to_tb_spec(self) -> Dict[str, Any]:
        d = super().to_tb_spec()
        d["address_bits"] = str(self.address_bits)
        d["data_bits"] = str(self.data_bits)
        d["clock_freq_khz"] = str(self.clock_freq_khz)
        d["has_pec"] = str(self.has_pec)
        d["has_timeout"] = str(self.has_timeout)
        return d


# Register default SMBus spec
_default_smbus = SMBusSpec(
    ip_name="smbus",
    bfm_files=["smbus_bfm.v"],
    tb_bfm_api=_SMBUS_BFM_API,
)
ip_registry["smbus"] = _default_smbus
