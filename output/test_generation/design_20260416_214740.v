// VerilogMaker Generated Code
// Specification: Create a FIFO buffer with depth 16 and 8-bit data width. Include full and empty flags, synchronous active-low reset.
// Timestamp: 2026-04-16T21:46:34.865833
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
    output wire full,
    output wire empty
);
    reg [DATA_WIDTH-1:0] mem [0:FIFO_DEPTH-1];
    reg [ADDR_WIDTH:0] write_ptr;
    reg [ADDR_WIDTH:0] read_ptr;
    
    // Full flag: pointers equal at lower bits, but write_ptr has overflow bit set
    assign full = (write_ptr[ADDR_WIDTH-1:0] == read_ptr[ADDR_WIDTH-1:0]) && 
                  (write_ptr[ADDR_WIDTH] != read_ptr[ADDR_WIDTH]);
    
    // Empty flag: pointers equal
    assign empty = (write_ptr == read_ptr);
    
    // Write pointer: increment on write, overflow bit set when full
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            write_ptr <= {ADDR_WIDTH+1{1'b0}};
        end else if (write_en && !full) begin
            mem[write_ptr[ADDR_WIDTH-1:0]] <= write_data;
            write_ptr <= write_ptr + 1;
        end
    end
    
    // Read pointer: increment on read
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            read_ptr <= {ADDR_WIDTH+1{1'b0}};
        end else if (read_en && !empty) begin
            read_data <= mem[read_ptr[ADDR_WIDTH-1:0]];
            read_ptr <= read_ptr + 1;
        end
    end
    
    // Initialize read_data to prevent X propagation
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            read_data <= {DATA_WIDTH{1'b0}};
        end
    end
    
endmodule