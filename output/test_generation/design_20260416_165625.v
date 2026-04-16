// VerilogMaker Generated Code
// Specification: Create a UART transmitter and receiver module (combined UART controller) with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), BAUD_RATE (default 115_200)
- Ports: clk, rst_n (synchronous active-low reset), uart_tx (output), uart_rx (input), tx_start (input), tx_data (8-bit input), tx_done (output), rx_data (8-bit output), rx_valid (output), rx_error (output for framing/parity error)
- Implement 8-N-1 UART protocol (8 data bits, no parity, 1 stop bit)
- Transmitter: shift out data LSB-first on tx_start, assert tx_done when complete
- Receiver: detect start bit on falling edge of uart_rx, sample at center of each bit, assemble 8 bits, assert rx_valid on stop bit
- Use synchronous active-low reset, non-blocking assignments for sequential logic
// Timestamp: 2026-04-16T16:56:02.636604
// Success: True
// Model: gemini-2.5-flash
//

module uart_controller (
    input wire clk,
    input wire rst_n,

    output wire uart_tx,
    input wire uart_rx,

    input wire tx_start,
    input wire [7:0] tx_data,
    output wire tx_done,

    output wire [7:0] rx_data,
    output wire rx_valid,
    output wire rx_error
);

    parameter CLK_FREQ  = 50_000_000; // Clock frequency in Hz
    parameter BAUD_RATE = 115_200;    // Baud rate

    // Calculate clock cycles per bit
    localparam CLKS_PER_BIT = CLK_FREQ / BAUD_RATE;

endmodule