"""
I2C IP specification.

Describes the interface contract, configurable parameters, and BFM API
for an I2C master controller.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from verilog_gen.ip.catalog import IPSpec, ip_registry

# ── BFM task API description injected into the TB writer prompt ─────────────
#
# DESIGN NOTE: i2c_master_ctrl is the I2C MASTER — the DUT drives SCL and SDA.
# The testbench models the SLAVE side: it monitors the bus and provides ACKs.
# The i2c_bfm.v module is compiled alongside the TB for pull-up modelling.
#
_I2C_BFM_API = """\
I2C MASTER DUT TESTBENCH TEMPLATE
==================================
The DUT (i2c_master_ctrl) IS the I2C master — it drives SCL and SDA.
Your testbench models the SLAVE side: watch the bus and pull SDA low to ACK.

CRITICAL WIRING (use these exact signal names and connections):
  // Open-drain bus: DUT output is wire, slave pulls SDA low to ACK
  wire        scl;               // open-drain SCL bus
  wire        sda;               // open-drain SDA bus
  reg         slave_sda_drive;   // slave ACK: 1 = pull SDA low
  // DUT open-drain outputs + slave ACK + pull-ups form the bus:
  assign (weak1, highz0) scl = 1'b1;  // pull-up resistor
  assign (weak1, highz0) sda = 1'b1;  // pull-up resistor
  assign scl = scl_o;                 // DUT drives SCL
  // SDA: DUT can pull low via sda_o; slave can pull low via slave_sda_drive
  assign sda = (sda_o === 1'b0 || slave_sda_drive) ? 1'b0 : 1'bz;
  // Feed bus lines back to DUT inputs so DUT reads actual bus state:
  assign scl_i_conn = scl;
  assign sda_i_conn = sda;

  // DUT connection wires:
  wire        scl_i_conn;
  wire        sda_i_conn;
  // Connect to DUT ports: .scl_i(scl_i_conn), .sda_i(sda_i_conn)

PRESCALE VALUE:
  // For 10 MHz clk (period=100 ns) targeting 400 kHz I2C:
  //   prescale = 10_000_000 / (4 * 400_000) - 1 = 5
  // Set prescale=5 in the testbench initial block.
  // Each I2C bit takes 4*(prescale+1) = 24 clk cycles at prescale=5.

SLAVE ACK MODEL:
  // initialise:  slave_sda_drive = 0;
  // To ACK a byte: pulse slave_sda_drive=1 for the ACK slot duration.
  // Count clk cycles: after cmd_valid pulse, wait for busy to assert,
  // then wait for 9 SCL transitions (8 data bits + 1 ACK bit) before
  // releasing slave_sda_drive.
  // Simplest approach: use a blocking wait loop watching sda/scl transitions.

TESTBENCH STIMULUS PATTERN (write transaction):
  // Step 1: set prescale, assert reset, release reset
  prescale = 16'd5;
  rst_n = 0; @(posedge clk); @(posedge clk); rst_n = 1; @(posedge clk); #1;

  // Step 2: wait for cmd_ready
  wait_cycles = 0;
  while (cmd_ready !== 1'b1 && wait_cycles < 100) begin
    @(posedge clk); #1; wait_cycles = wait_cycles + 1;
  end

  // Step 3: pulse cmd interface for one clock
  cmd_valid = 1'b1; cmd_read = 1'b0;
  cmd_addr  = 7'h55; cmd_wdata = 8'hAB;
  @(posedge clk); #1;
  cmd_valid = 1'b0;

  // Step 4: wait for busy to assert (transaction started)
  wait_cycles = 0;
  while (busy !== 1'b1 && wait_cycles < 20) begin
    @(posedge clk); #1; wait_cycles = wait_cycles + 1;
  end

  // Step 5: slave ACKs address byte then data byte
  // ACK slot = after 8 SCL cycles = 8 * 4 * (prescale+1) = 192 clk cycles
  slave_sda_drive = 1'b0;
  // Wait 200 clk cycles then ACK address
  repeat (200) @(posedge clk);
  slave_sda_drive = 1'b1;       // pull SDA low: ACK
  repeat (4*(5+1)) @(posedge clk);  // hold for ~1 SCL period
  slave_sda_drive = 1'b0;       // release

  // ACK data byte similarly (another 8 SCL cycles = 192 clk cycles later)
  repeat (192) @(posedge clk);
  slave_sda_drive = 1'b1;
  repeat (4*(5+1)) @(posedge clk);
  slave_sda_drive = 1'b0;

  // Step 6: wait for cmd_ready to return (transaction complete)
  wait_cycles = 0;
  while (cmd_ready !== 1'b1 && wait_cycles < 2000) begin
    @(posedge clk); #1; wait_cycles = wait_cycles + 1;
  end
  if (cmd_ready !== 1'b1) begin
    $display("FAIL: cmd_ready did not return after write"); fail_count = fail_count+1;
  end

SELF-CHECKING ASSERTION STYLE:
  // Always use bounded while loops — never unbounded while(1)
  // Always declare loop variables (integer wait_cycles) at MODULE level
  // After @(posedge clk) always add #1 before reading DUT outputs
"""


@dataclass
class I2CSpec(IPSpec):
    """
    Configuration for an I2C master controller.

    Attributes:
        address_bits:       7 or 10 (10-bit addressing is optional extension).
        data_bits:          Data bus width; almost always 8 for I2C.
        clock_freq_khz:     Target SCL frequency: 100 (standard), 400 (fast),
                            or 1000 (fast-plus).
        has_clock_stretch:  Whether the master must honour slave clock stretching.
        has_multi_master:   Whether bus arbitration logic is required.
    """

    address_bits: int = 7
    data_bits: int = 8
    clock_freq_khz: int = 400
    has_clock_stretch: bool = True
    has_multi_master: bool = False

    # ── IPSpec defaults for I2C ───────────────────────────────────────────

    def __post_init__(self):
        if not self.ip_name:
            self.ip_name = "i2c"
        if not self.bfm_files:
            self.bfm_files = ["i2c_bfm.v"]
        if not self.reference_url:
            self.reference_url = (
                "https://raw.githubusercontent.com/alexforencich/"
                "verilog-i2c/master/rtl/i2c_master.v"
            )
        if not self.tb_bfm_api:
            self.tb_bfm_api = _I2C_BFM_API

    def to_tb_spec(self) -> dict:
        base = super().to_tb_spec()
        base.update({
            "address_bits": str(self.address_bits),
            "data_bits": str(self.data_bits),
            "clock_freq_khz": str(self.clock_freq_khz),
            "has_clock_stretch": str(self.has_clock_stretch),
        })
        return base


# Register the default I2C spec instance.
_default_i2c = I2CSpec(ip_name="i2c")
ip_registry["i2c"] = _default_i2c
