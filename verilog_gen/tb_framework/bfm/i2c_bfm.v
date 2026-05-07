/*
 * i2c_bfm.v — I2C Bus Functional Model
 *
 * Verilog-2001 task library for I2C master stimulus generation.
 * Compile alongside DUT and testbench:
 *   iverilog -o sim tb.v dut.v i2c_bfm.v
 *
 * The testbench must declare and wire the following signals BEFORE
 * instantiating this module:
 *
 *   reg  scl_drv;                              // 1 → pull SCL low
 *   reg  sda_drv;                              // 1 → pull SDA low
 *   wire scl;                                  // open-drain bus line
 *   wire sda;                                  // open-drain bus line
 *   assign scl = scl_drv ? 1'b0 : 1'bz;
 *   assign sda = sda_drv ? 1'b0 : 1'bz;
 *   assign (weak1, highz0) scl = 1'b1;         // pull-up resistor model
 *   assign (weak1, highz0) sda = 1'b1;         // pull-up resistor model
 *   integer SCL_HALF;                          // half-period ticks (e.g. 1250 for 400 kHz / 1 ns)
 *
 * Usage — compile the module separately then `include or just add to iverilog cmd.
 */

`timescale 1ns/1ps

module i2c_bfm (
    inout wire scl,
    inout wire sda
);

// ── Internal open-drain drivers ────────────────────────────────────────────
reg scl_drv;
reg sda_drv;

assign scl = scl_drv ? 1'b0 : 1'bz;
assign sda = sda_drv ? 1'b0 : 1'bz;

// Pull-up resistor model
assign (weak1, highz0) scl = 1'b1;
assign (weak1, highz0) sda = 1'b1;

// Default half-period: 1250 ns (400 kHz with 1 ns timescale)
integer SCL_HALF;

initial begin
    scl_drv  = 0;
    sda_drv  = 0;
    SCL_HALF = 1250;
end

// ── Task: i2c_start ────────────────────────────────────────────────────────
// START condition: SDA falls while SCL is HIGH.
task i2c_start;
begin
    // Ensure bus idle (both high)
    sda_drv = 0;
    scl_drv = 0;
    #(SCL_HALF);
    // Pull SDA low first
    sda_drv = 1;
    #(SCL_HALF);
    // Then pull SCL low — data phase begins
    scl_drv = 1;
    #(SCL_HALF);
end
endtask

// ── Task: i2c_repeated_start ───────────────────────────────────────────────
// Repeated START: release SDA and SCL, then re-assert START.
task i2c_repeated_start;
begin
    // Release SDA while SCL is still low
    sda_drv = 0;
    #(SCL_HALF);
    // Release SCL (rises)
    scl_drv = 0;
    #(SCL_HALF);
    // Now assert START again
    sda_drv = 1;
    #(SCL_HALF);
    scl_drv = 1;
    #(SCL_HALF);
end
endtask

// ── Task: i2c_stop ─────────────────────────────────────────────────────────
// STOP condition: SDA rises while SCL is HIGH.
task i2c_stop;
begin
    // Pull SDA low first (while SCL still low)
    sda_drv = 1;
    #(SCL_HALF);
    // Release SCL (rises)
    scl_drv = 0;
    #(SCL_HALF);
    // Release SDA (rises) — STOP
    sda_drv = 0;
    #(SCL_HALF);
end
endtask

// ── Task: i2c_write_byte ───────────────────────────────────────────────────
// Clock out 8 bits MSB-first, then read ACK bit.
// got_ack = 1 when slave pulled SDA low (ACK); 0 when NAK.
task i2c_write_byte;
    input  [7:0] data;
    output       got_ack;
    integer      bit_idx;
begin
    for (bit_idx = 7; bit_idx >= 0; bit_idx = bit_idx - 1) begin
        // SCL is low — set data bit
        sda_drv = ~data[bit_idx];  // drv=1 → low on bus; drv=0 → releases to pull-up (1)
        #(SCL_HALF);
        // Release SCL (rises) — slave samples here
        scl_drv = 0;
        #(SCL_HALF * 2);
        // Pull SCL low again
        scl_drv = 1;
        #(SCL_HALF);
    end
    // Release SDA for ACK bit
    sda_drv = 0;
    #(SCL_HALF);
    // Release SCL for ACK
    scl_drv = 0;
    #(SCL_HALF);
    // Sample ACK: SDA low means slave ACKed
    got_ack = (sda === 1'b0) ? 1 : 0;
    #(SCL_HALF);
    // Pull SCL low to end ACK bit
    scl_drv = 1;
    #(SCL_HALF);
end
endtask

// ── Task: i2c_read_byte ────────────────────────────────────────────────────
// Clock in 8 bits MSB-first; master sends ACK(send_nak=0) or NAK(send_nak=1).
task i2c_read_byte;
    output [7:0] data;
    input        send_nak;
    integer      bit_idx;
    reg          bit_val;
begin
    data = 8'h00;
    // Release SDA so slave can drive
    sda_drv = 0;
    for (bit_idx = 7; bit_idx >= 0; bit_idx = bit_idx - 1) begin
        #(SCL_HALF);
        // Release SCL (rises) — master samples
        scl_drv = 0;
        #(SCL_HALF);
        bit_val = sda;
        data[bit_idx] = bit_val;
        #(SCL_HALF);
        // Pull SCL low
        scl_drv = 1;
        #(SCL_HALF);
    end
    // Send ACK/NAK: drive SDA low for ACK, release for NAK
    sda_drv = send_nak ? 0 : 1;
    #(SCL_HALF);
    scl_drv = 0;
    #(SCL_HALF * 2);
    scl_drv = 1;
    sda_drv = 0;
    #(SCL_HALF);
end
endtask

endmodule
