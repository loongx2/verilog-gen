// VerilogMaker Generated Code
// Specification: Create a FIFO buffer with depth 16 and 8-bit data width. Include full and empty flags, synchronous active-low reset.
// Timestamp: 2026-04-16T16:55:15.738250
// Success: True
// Model: gemini-2.5-flash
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

    // Internal memory for FIFO storage
    reg [DATA_WIDTH-1:0] mem [0:FIFO_DEPTH-1];

    // Pointers for read and write operations
    // ADDR_WIDTH+1 bits are used to distinguish between full and empty conditions
    reg [ADDR_WIDTH:0] write_ptr;
    reg [ADDR_WIDTH:0] read_ptr;

    // Full and Empty flags logic
    // Full: Pointers have the same lower bits but different MSB (overflow bit)
    assign full = (write_ptr[ADDR_WIDTH-1:0] == read_ptr[ADDR_WIDTH-1:0]) &&
                  (write_ptr[ADDR_WIDTH] != read_ptr[ADDR_WIDTH]);
    // Empty: Pointers are exactly the same
    assign empty = (write_ptr == read_ptr);

    // Main sequential logic for pointers and data operations
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Reset all registers to initial states
            write_ptr <= {ADDR_WIDTH+1{1'b0}}; // Initialize write pointer to 0
            read_ptr <= {ADDR_WIDTH+1{1'b0}};  // Initialize read pointer to 0
            read_data <= {DATA_WIDTH{1'b0}};   // Initialize read_data to 0
        end else begin
            // Write operation
            if (write_en && !full) begin
                mem[write_ptr[ADDR_WIDTH-1:0]] <= write_data; // Write data to memory at current write_ptr address
                write_ptr <= write_ptr + 1;                   // Increment write pointer
            end

            // Read operation
            if (read_en && !empty) begin
                read_data <= mem[read_ptr[ADDR_WIDTH-1:0]]; // Read data from memory at current read_ptr address
                read_ptr <= read_ptr + 1;                    // Increment read pointer
            end
        end
    end

endmodule