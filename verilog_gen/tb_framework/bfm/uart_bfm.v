`timescale 1ns/1ps
/**
 * UART Bus Functional Model (BFM) — Verilog-2001
 *
 * Provides task-based UART stimulus for testbenches.
 * Models a UART transceiver at the bit level with configurable baud rate.
 *
 * Usage: Include as aux_files in VerilogSimulator.execute().
 *        Call uart_send_byte() and uart_receive_byte() from the testbench.
 */
module uart_bfm (
    input  wire rx,          // UART receive line (connect to DUT txd)
    output reg  tx,          // UART transmit line (connect to DUT rxd)
    input  wire clk,         // Testbench clock (must be >= 8x baud rate)
    input  wire [15:0] prescale  // Baud prescaler: Fclk / (baud * 8)
);

    // Half-bit time in clock cycles (for sampling at bit center)
    function [15:0] half_bit_time;
        input [15:0] p;
        half_bit_time = p >> 1;  // prescale / 2
    endfunction

    /**
     * uart_send_byte — Send a byte on the UART TX line.
     *
     * Format: 1 start bit (low), 8 data bits (LSB first), 1 stop bit (high).
     *
     * @param data   Byte to transmit
     */
    task uart_send_byte;
        input [7:0] data;
        reg [15:0] bit_cycles;
        reg [3:0] i;
        begin
            bit_cycles = prescale;

            // Start bit (low)
            tx = 1'b0;
            repeat(bit_cycles) @(posedge clk);

            // 8 data bits, LSB first
            for (i = 0; i < 8; i = i + 1) begin
                tx = data[i];
                repeat(bit_cycles) @(posedge clk);
            end

            // Stop bit (high)
            tx = 1'b1;
            repeat(bit_cycles) @(posedge clk);
        end
    endtask

    /**
     * uart_receive_byte — Receive a byte from the UART RX line.
     *
     * Waits for a start bit, then samples 8 data bits at the bit center.
     * Returns the received byte and a frame error flag.
     *
     * @param data        Received byte (output)
     * @param frame_error Set if stop bit is not detected (output)
     */
    task uart_receive_byte;
        output [7:0] data;
        output frame_error;
        reg [15:0] bit_cycles;
        reg [15:0] half_cycles;
        reg [3:0] i;
        begin
            bit_cycles = prescale;
            half_cycles = bit_cycles >> 1;

            // Wait for start bit (rx goes low)
            @(posedge clk);
            while (rx === 1'b1) @(posedge clk);

            // Wait half a bit time to sample at bit center
            repeat(half_cycles) @(posedge clk);

            // Sample 8 data bits at bit center, LSB first
            for (i = 0; i < 8; i = i + 1) begin
                data[i] = rx;
                repeat(bit_cycles) @(posedge clk);
            end

            // Sample stop bit
            frame_error = (rx !== 1'b1);

            // Wait remaining half bit time
            repeat(half_cycles) @(posedge clk);
        end
    endtask

    /**
     * uart_check_loopback — Send a byte and verify it loops back correctly.
     *
     * Useful for self-checking testbenches where DUT txd → rxd.
     *
     * @param sent_byte    Byte transmitted by DUT
     * @param recv_byte    Byte received by DUT
     * @param match        1 if bytes match, 0 otherwise
     */
    task uart_check_loopback;
        input [7:0] sent_byte;
        input [7:0] recv_byte;
        output match;
        begin
            match = (sent_byte === recv_byte);
        end
    endtask

endmodule
