// VerilogMaker Generated Code
// Specification: Create a Quad SPI (QSPI) controller module with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), SPI_CLOCK_DIV (default 4)
- Ports: clk, rst_n (synchronous active-low reset), spi_sck (output), spi_cs_n (output), spi_io (4-bit inout for MOSI/MISO/IO2/IO3), start (input), mode (2-bit input: 00=single, 01=dual, 10=quad), cmd (8-bit input for command byte), addr (24-bit input), tx_data (32-bit input), rx_data (32-bit output), length (5-bit input for data length in bytes), done (output), busy (output)
- Implement SPI modes: single (MOSI/MISO), dual (2-bit IO), quad (4-bit IO)
- Support command phase (8-bit), address phase (24-bit), and data phase (variable length up to 32 bytes)
- Use a state machine (FSM) for protocol sequencing
- Use synchronous active-low reset, non-blocking assignments for sequential logic, and explicit state encoding with localparam
// Timestamp: 2026-04-16T16:56:26.176100
// Success: True
// Model: gemini-2.5-flash
//

module qspi_controller (
    input wire clk,
    input wire rst_n,

    output reg spi_sck,
    output reg spi_cs_n,
    inout wire [3:0] spi_io,

    input wire start,
    input wire [1:0] mode,       // 00=single, 01=dual, 10=quad
    input wire [7:0] cmd,
    input wire [23:0] addr,
    input wire [31:0] tx_data,  // Data to transmit
    output reg [31:0] rx_data,  // Data received
    input wire [4:0] length    //
);
endmodule