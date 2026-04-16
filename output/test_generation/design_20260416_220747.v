// VerilogMaker Generated Code
// Specification: Create a FIFO buffer with depth 16 and 8-bit data width. Include full and empty flags, synchronous active-low reset.
// Timestamp: 2026-04-16T22:06:21.114134
// Success: True
// Model: qwen3.5:9b
//

module fifo #(
    parameter DATA_WIDTH = 8,
    parameter FIFO_DEPTH = 16,
    parameter ADDR_WIDTH = $clog2(FIFO_DEPTH)
)(
    input wire clk,
    input wire rst_n,
    input wire write_en,
    input wire [DATA_WIDTH-1:0] write_data,
    input wire read_en,
    output reg [DATA_WIDTH-1:0] read_data,
    output reg full,
    output reg empty
);
    
    reg [DATA_WIDTH-1:0] mem [0:FIFO_DEPTH-1];
    reg [ADDR_WIDTH+1:0] write_ptr; //
endmodule