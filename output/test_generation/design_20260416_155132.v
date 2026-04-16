// VerilogMaker Generated Code
// Specification: Create a UART transmitter and receiver module (combined UART controller) with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), BAUD_RATE (default 115_200)
- Ports: clk, rst_n (synchronous active-low reset), uart_tx (output), uart_rx (input), tx_start (input), tx_data (8-bit input), tx_done (output), rx_data (8-bit output), rx_valid (output), rx_error (output for framing/parity error)
- Implement 8-N-1 UART protocol (8 data bits, no parity, 1 stop bit)
- Transmitter: shift out data LSB-first on tx_start, assert tx_done when complete
- Receiver: detect start bit on falling edge of uart_rx, sample at center of each bit, assemble 8 bits, assert rx_valid on stop bit
- Use synchronous active-low reset, non-blocking assignments for sequential logic
// Timestamp: 2026-04-16T15:49:10.388649
// Success: False
// Model: gemini-2.5-flash
//

module uart_controller (
    input wire clk,
    input wire rst_n,

    // Transmitter Interface
    output wire uart_tx,
    input wire tx_start,
    input wire [7:0] tx_data,
    output wire tx_done,

    // Receiver Interface
    input wire uart_rx,
    output wire [7:0] rx_data,
    output wire rx_valid,
    output wire rx_error
);

    parameter CLK_FREQ = 50_000_000; // Default clock frequency 50 MHz
    parameter BAUD_RATE = 115_200;   // Default baud rate 11520