"""
IP-specific RTL generation prompts.

Each prompt instructs the LLM to generate a Verilog-2001 RTL module for a
specific protocol, guided by:
  1. Curated Verilog-2001 code patterns from RTLComplianceDB  (``{rag_context}``)
  2. A truncated open-source reference implementation          (``{reference_rtl}``)
  3. The user specification                                    (``{user_spec}``)

Token budget (approximate):
  {rag_context}   ≈  700 tokens  (targeted, always-correct examples)
  {reference_rtl} ≈  500 tokens  (truncated to 2 000 chars for structural cues)
  prompt scaffold ≈  400 tokens
  Total:          ≈ 1 600 tokens  vs previous ≈ 2 400 tokens  (≈33 % saving)
"""

# ── I2C Master RTL Generation Prompt ─────────────────────────────────────────

I2C_RTL_PROMPT = """\
You are an expert Verilog-2001 RTL Design Engineer. Generate a complete,
synthesisable I2C master controller module in Verilog-2001.

{rag_context}

REFERENCE IMPLEMENTATION (structural guide only — do NOT copy its coding style):
{reference_rtl}

USER SPECIFICATION:
{user_spec}

REQUIRED INTERFACE (use EXACTLY these port names and directions):
  module i2c_master_ctrl (
      input  wire        clk,           // System clock
      input  wire        rst_n,         // Active-low synchronous reset
      // User command interface
      input  wire        cmd_valid,     // Pulse: start a transaction
      input  wire        cmd_read,      // 1=read, 0=write
      input  wire [6:0]  cmd_addr,      // 7-bit slave address
      input  wire [7:0]  cmd_wdata,     // Byte to write (ignored for reads)
      output reg         cmd_ready,     // High when controller is idle
      // Read data output
      output reg  [7:0]  cmd_rdata,     // Received byte (valid when rdata_valid=1)
      output reg         rdata_valid,   // Pulse: cmd_rdata is valid
      // Status
      output reg         busy,          // High during a transaction
      output reg         missed_ack,    // Pulsed when slave did not ACK
      // I2C bus (open-drain — connect to tristate pads externally)
      input  wire        scl_i,         // SCL pad input
      output wire        scl_o,         // SCL open-drain output (driven by assign)
      input  wire        sda_i,         // SDA pad input
      output wire        sda_o,         // SDA open-drain output (driven by assign)
      // Prescaler: set to clk_freq/(4*i2c_freq) - 1
      input  wire [15:0] prescale
  );

  // MANDATORY internal signals for open-drain outputs (include verbatim):
  reg scl_oe;  // 1 = drive SCL low; 0 = release (external pull-up → high)
  reg sda_oe;  // 1 = drive SDA low; 0 = release
  assign scl_o = scl_oe ? 1'b0 : 1'bz;
  assign sda_o = sda_oe ? 1'b0 : 1'bz;

CODING RULES:
1. Verilog-2001 ONLY — no SystemVerilog keywords.
2. Sequential always: always @(posedge clk or negedge rst_n) with <= assignments.
3. Combinational always: always @(*) with = assignments; set defaults for every output.
4. Use localparam for FSM state encoding.
5. Initialise ALL registers on rst_n assertion.
6. scl_o and sda_o are output wire — drive them through assign + internal reg scl_oe/sda_oe.
   Drive scl_oe/sda_oe ONLY from always blocks with <=.
7. Generate START, address, data bits, ACK/NAK, STOP using the prescale counter.
8. Implement clock stretching: after releasing SCL verify scl_i === 1'b1 before advancing.
9. For-loop variables: declare integer i; at module level; NEVER inside for().
10. Tasks with multiple statements MUST wrap the body in begin...end.
11. NEVER use: logic, always_ff, always_comb, unique case, priority case,
    int, byte, bit, i++, i--, assign driving a reg, or for(type var=...).
12. Output ONLY the complete Verilog module. No explanations, no markdown fences.
    Start with 'module' and end with 'endmodule'.
"""


# ── RTL Compliance Repair Prompt ──────────────────────────────────────────────
# Used by IPWorkflow when the static validator finds violations after generation.

RTL_REPAIR_PROMPT = """\
You are a Verilog-2001 RTL compliance repair specialist targeting iverilog.
The module below was generated but contains Verilog-2001 violations detected by
a static checker.  Fix every listed violation.

{violations}

CURRENT MODULE (contains violations — fix it):
{dut_code}

REPAIR RULES (fix ONLY the violations; do not alter logic or port names):
  logic / bit / byte        →  wire / reg / reg [7:0]
  always_ff                 →  always @(posedge clk or negedge rst_n)
  always_comb               →  always @(*)
  unique/priority case      →  case
  i++ / i--                 →  i = i + 1 / i = i - 1
  for(type var=...)         →  declare integer var; at module level; then for(var=...)
  assign X (X is reg)       →  remove assign; drive X from always block with <=
  task multi-stmt no begin  →  task t; begin stmt1; stmt2; end endtask
  output reg scl_o/sda_o    →  change to output wire; add internal reg scl_oe/sda_oe;
                               add assign scl_o = scl_oe ? 1'b0 : 1'bz;

OUTPUT: Return ONLY the complete corrected module. No explanations, no markdown.
Start with 'module' and end with 'endmodule'.
"""


# ── UART RTL Generation Prompt ───────────────────────────────────────────────

UART_RTL_PROMPT = """\
You are an expert Verilog-2001 RTL Design Engineer. Generate a complete,
synthesisable UART transceiver module in Verilog-2001.

{rag_context}

REFERENCE IMPLEMENTATION (structural guide only — do NOT copy its coding style):
{reference_rtl}

USER SPECIFICATION:
{user_spec}

REQUIRED INTERFACE (use EXACTLY these port names and directions):
  module uart_ctrl (
      input  wire        clk,             // System clock
      input  wire        rst,             // Active-high synchronous reset
      // AXI-Stream transmit input
      input  wire [7:0]  s_axis_tdata,    // Byte to transmit
      input  wire        s_axis_tvalid,   // Transmit data is valid
      output wire        s_axis_tready,   // Ready to accept data
      // AXI-Stream receive output
      output wire [7:0]  m_axis_tdata,    // Received byte
      output wire        m_axis_tvalid,   // Received data is valid
      input  wire        m_axis_tready,   // Consumer ready
      // UART physical pins
      input  wire        rxd,             // UART receive pin
      output wire        txd,             // UART transmit pin
      // Status flags
      output wire        tx_busy,         // High while transmitting
      output wire        rx_busy,         // High while receiving
      output wire        rx_overrun_error, // New byte arrived before previous read
      output wire        rx_frame_error,  // Stop bit not detected
      // Baud rate configuration
      input  wire [15:0] prescale         // Fclk / (baud * 8)
  );

CODING RULES:
1. Verilog-2001 ONLY — no SystemVerilog keywords.
2. Sequential always: always @(posedge clk or posedge rst) with <= assignments.
3. Combinational always: always @(*) with = assignments; set defaults for every output.
4. Separate uart_tx and uart_rx sub-modules or use a single module with clear TX/RX FSMs.
5. Baud generator: use prescale counter to generate bit-enable pulses (prescale cycles per bit).
6. TX FSM: idle → start bit (txd=0) → 8 data bits LSB-first → stop bit (txd=1) → idle.
7. RX FSM: idle → detect start bit (rxd=0) → sample at bit center → 8 data bits → verify stop bit → idle.
8. AXI-Stream handshake: s_axis_tready high when TX FIFO can accept data;
   m_axis_tvalid high when RX has data ready.
9. Use localparam for FSM state encoding.
10. Initialise ALL registers on rst assertion.
11. For-loop variables: declare integer i; at module level; NEVER inside for().
12. NEVER use: logic, always_ff, always_comb, unique case, priority case,
    int, byte, bit, i++, i--, assign driving a reg, or for(type var=...).
13. Output ONLY the complete Verilog module. No explanations, no markdown fences.
    Start with 'module' and end with 'endmodule'.
"""


# ── SPI RTL Generation Prompt ────────────────────────────────────────────────

SPI_RTL_PROMPT = """\
You are an expert Verilog-2001 RTL Design Engineer. Generate a complete,
synthesisable SPI master controller module in Verilog-2001.

{rag_context}

REFERENCE IMPLEMENTATION (structural guide only — do NOT copy its coding style):
{reference_rtl}

USER SPECIFICATION:
{user_spec}

REQUIRED INTERFACE (use EXACTLY these port names and directions):
  module spi_master_ctrl (
      input  wire        clk,             // System clock
      input  wire        rst,             // Active-high synchronous reset
      // User command interface
      input  wire        cmd_valid,       // Pulse: start a transfer
      input  wire        cmd_read,        // 1=read-only, 0=write or full-duplex
      input  wire [7:0]  cmd_wdata,       // Byte to transmit
      output reg         cmd_ready,       // High when controller is idle
      output reg  [7:0]  cmd_rdata,       // Received byte
      output reg         rdata_valid,     // Pulse: cmd_rdata is valid
      // Status
      output reg         busy,            // High during a transfer
      // SPI bus signals (standard mode)
      output wire        sck,             // SPI clock
      output wire        mosi,            // Master-out, slave-in
      input  wire        miso,            // Master-in, slave-out
      output wire        cs_n,            // Chip select (active-low)
      // Quad/Octal mode (only used when bus_width > 1)
      output reg  [3:0]  io_out,          // Quad-mode output
      input  wire [3:0]  io_in,           // Quad-mode input
      output reg         io_oe,           // Quad-mode output enable
      // Configuration
      input  wire [15:0] clk_div,         // SCK = clk / (2 * (clk_div+1))
      input  wire [1:0]  spi_mode,        // 00=mode0, 01=mode1, 10=mode2, 11=mode3
      input  wire [2:0]  bus_width        // 1=std, 2=dual, 4=quad, 8=octal
  );

  // MANDATORY internal signals for output drivers (include verbatim):
  reg sck_reg, mosi_reg, cs_n_reg;
  assign sck  = sck_reg;
  assign mosi = mosi_reg;
  assign cs_n = cs_n_reg;

CODING RULES:
1. Verilog-2001 ONLY — no SystemVerilog keywords.
2. Sequential always: always @(posedge clk or posedge rst) with <= assignments.
3. Combinational always: always @(*) with = assignments; set defaults for every output.
4. Use localparam for FSM state encoding.
5. Initialise ALL registers on rst assertion.
6. sck, mosi, cs_n are output wire — drive through assign + internal reg.
7. SPI clock generation: use clk_div counter to produce SCK at desired frequency.
8. Support SPI modes 0-3 via spi_mode input (CPOL, CPHA control).
9. For standard mode (bus_width=1): shift data MSB-first on MOSI, sample MISO.
10. For quad mode (bus_width=4): use io_out/io_in with io_oe for direction control.
11. For-loop variables: declare integer i; at module level; NEVER inside for().
12. NEVER use: logic, always_ff, always_comb, unique case, priority case,
    int, byte, bit, i++, i--, assign driving a reg, or for(type var=...).
13. Output ONLY the complete Verilog module. No explanations, no markdown fences.
    Start with 'module' and end with 'endmodule'.
"""


# ── I3C RTL Generation Prompt ────────────────────────────────────────────────

I3C_RTL_PROMPT = """\
You are an expert Verilog-2001 RTL Design Engineer. Generate a complete,
synthesisable I3C (Improved I2C) master controller module in Verilog-2001.

{rag_context}

REFERENCE IMPLEMENTATION: (no open-source reference available — design from spec)
{reference_rtl}

USER SPECIFICATION:
{user_spec}

REQUIRED INTERFACE (use EXACTLY these port names and directions):
  module i3c_master_ctrl (
      input  wire        clk,             // System clock
      input  wire        rst_n,           // Active-low synchronous reset
      // User command interface
      input  wire        cmd_valid,       // Pulse: start a transaction
      input  wire        cmd_read,        // 1=read, 0=write
      input  wire [6:0]  cmd_addr,        // 7-bit dynamic slave address
      input  wire [7:0]  cmd_wdata,       // Byte to write
      output reg         cmd_ready,       // High when controller is idle
      output reg  [7:0]  cmd_rdata,       // Received byte
      output reg         rdata_valid,     // Pulse: cmd_rdata is valid
      // Status
      output reg         busy,            // High during a transaction
      output reg         missed_ack,      // Pulsed when slave did not ACK
      output wire        ibi_received,    // High when IBI detected
      // I3C bus (open-drain or push-pull)
      input  wire        scl_i,           // SCL pad input
      output wire        scl_o,           // SCL output
      input  wire        sda_i,           // SDA pad input
      output wire        sda_o,           // SDA output
      output reg         sda_oe,          // SDA output enable (1=drive, 0=release)
      output reg         push_pull_en,    // 1=push-pull mode, 0=open-drain
      // Configuration
      input  wire [15:0] prescale,        // SCL frequency divisor
      input  wire        use_pp           // Use push-pull for data phase
  );

  // MANDATORY internal signals for output drivers:
  reg scl_oe;
  assign scl_o = scl_oe ? 1'b0 : 1'bz;
  // sda_o is driven conditionally: open-drain or push-pull
  assign sda_o = (push_pull_en && sda_oe) ? 1'b1 : (sda_oe ? 1'b0 : 1'bz);

CODING RULES:
1. Verilog-2001 ONLY — no SystemVerilog keywords.
2. I3C is similar to I2C but adds: push-pull mode, IBI (in-band interrupt),
   and dynamic address assignment capability.
3. Sequential always: always @(posedge clk or negedge rst_n) with <= assignments.
4. Combinational always: always @(*) with = assignments; set defaults for every output.
5. Use localparam for FSM state encoding.
6. Initialise ALL registers on rst_n assertion.
7. SCL generation: use prescale counter; support clock stretching (wait for scl_i).
8. Push-pull mode: when push_pull_en=1, SDA is driven high (not released).
9. IBI detection: if sda_i falls while in idle state, assert ibi_received.
10. For-loop variables: declare integer i; at module level; NEVER inside for().
11. NEVER use: logic, always_ff, always_comb, unique case, priority case,
    int, byte, bit, i++, i--, assign driving a reg, or for(type var=...).
12. Output ONLY the complete Verilog module. No explanations, no markdown fences.
    Start with 'module' and end with 'endmodule'.
"""


# ── SMBus RTL Generation Prompt ──────────────────────────────────────────────

SMBUS_RTL_PROMPT = """\
You are an expert Verilog-2001 RTL Design Engineer. Generate a complete,
synthesisable SMBus (System Management Bus) master controller module in Verilog-2001.

{rag_context}

REFERENCE IMPLEMENTATION: (SMBus is derived from I2C — reference I2C patterns)
{reference_rtl}

USER SPECIFICATION:
{user_spec}

REQUIRED INTERFACE (use EXACTLY these port names and directions):
  module smbus_master_ctrl (
      input  wire        clk,             // System clock
      input  wire        rst_n,           // Active-low synchronous reset
      // User command interface
      input  wire        cmd_valid,       // Pulse: start a transaction
      input  wire        cmd_read,        // 1=read, 0=write
      input  wire [6:0]  cmd_addr,        // 7-bit slave address
      input  wire [7:0]  cmd_wdata,       // Byte to write
      output reg         cmd_ready,       // High when controller is idle
      output reg  [7:0]  cmd_rdata,       // Received byte
      output reg         rdata_valid,     // Pulse: cmd_rdata is valid
      // Status
      output reg         busy,            // High during a transaction
      output reg         missed_ack,      // Pulsed when slave did not ACK
      output wire        timeout_error,   // Pulsed when SMBus timeout exceeded
      output wire        pec_error,       // Pulsed when PEC does not match
      output wire        alert_received,  // Pulsed when slave ALERT detected
      // SMBus bus (open-drain, same as I2C)
      input  wire        scl_i,           // SCL pad input
      output wire        scl_o,           // SCL open-drain output
      input  wire        sda_i,           // SDA pad input
      output wire        sda_o,           // SDA open-drain output
      // Configuration
      input  wire [15:0] prescale,        // SCL frequency divisor
      input  wire [31:0] timeout_cycles   // Timeout counter (clock cycles for 35ms)
  );

  // MANDATORY internal signals for open-drain outputs:
  reg scl_oe, sda_oe;
  assign scl_o = scl_oe ? 1'b0 : 1'bz;
  assign sda_o = sda_oe ? 1'b0 : 1'bz;

CODING RULES:
1. Verilog-2001 ONLY — no SystemVerilog keywords.
2. SMBus is derived from I2C with these additions:
   a. Timeout: if SCL is held low > 35ms, assert timeout_error and abort
   b. PEC: calculate CRC-8 for each byte, verify received PEC byte
   c. ALERT: detect SDA falling while idle → assert alert_received
3. CRC-8 polynomial: x^8 + x^2 + x + 1 (0x07). Compute byte-by-byte.
4. Sequential always: always @(posedge clk or negedge rst_n) with <= assignments.
5. Combinational always: always @(*) with = assignments; set defaults for every output.
6. Use localparam for FSM state encoding.
7. Initialise ALL registers on rst_n assertion.
8. Timeout counter: decrement on each clock cycle when SCL is low; if reaches 0, timeout.
9. For-loop variables: declare integer i; at module level; NEVER inside for().
10. NEVER use: logic, always_ff, always_comb, unique case, priority case,
    int, byte, bit, i++, i--, assign driving a reg, or for(type var=...).
11. Output ONLY the complete Verilog module. No explanations, no markdown fences.
    Start with 'module' and end with 'endmodule'.
"""
