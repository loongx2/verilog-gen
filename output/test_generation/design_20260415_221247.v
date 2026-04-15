// VerilogMaker Generated Code
// Specification: Create a FIFO buffer with depth 16 and 8-bit data width. Include full and empty flags, synchronous active-low reset.
// Timestamp: 2026-04-15T22:03:06.730398
// Success: False
// Model: gemma4:e4b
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

    // Memory storage: FIFO_DEPTH locations, DATA_WIDTH bits wide
    reg [DATA_WIDTH-1:0] mem [0:FIFO_DEPTH-1];

    // Pointers need ADDR_WIDTH + 1 bits to distinguish full/empty states
    localparam PTR_WIDTH = ADDR_WIDTH + 1;
    
    reg [PTR_WIDTH-1:0] write_ptr;
    reg [PTR_WIDTH-1:0] read_ptr;
    
    // --- Flag Logic ---
    // Empty: Pointers are exactly equal
    assign empty = (write_ptr == read_ptr);
    
    // Full: Lower ADDR_WIDTH bits are equal, but the MSB (PTR_WIDTH-1) differs.
    // This signifies that the write pointer has wrapped around one full cycle more than the read pointer.
    assign full = ((write_ptr[ADDR_WIDTH-1:0] == read_ptr[ADDR_WIDTH-1:0]) && 
                    (write_ptr[PTR_WIDTH-1] != read_ptr[PTR_WIDTH-1]));

    // --- State Register and Logic ---
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Reset pointers to 0
            write_ptr <= {PTR_WIDTH{1'b0}};
            read_ptr <= {PTR_WIDTH{1'b0}};
            // Clear output flags on reset (though they are combinational, good practice)
            read_data <= {DATA_WIDTH{1'b0}};
            full <= 1'b0;
            empty <= 1'b1;
        end else begin
            // Default assignments for combinational outputs within the block
            full <= 1'b0;
            empty <= 1'b0;

            // 1. Write Operation
            if (write_en && !full) begin
                // Write data to the memory location pointed to by the lower ADDR_WIDTH bits
                mem[write_ptr[ADDR_WIDTH-1:0]] <= write_data;
                write_ptr <= write_ptr + 1;
            end
            
            // 2. Read Operation
            if (read_en && !empty) begin
                // Output data from the memory location pointed to by the lower ADDR_WIDTH bits
                read_data <= mem[read_ptr[ADDR_WIDTH-1:0]];
                read_ptr <= read_ptr + 1;
            end
            
            // Re-evaluate flags combinatorially based on current state, though assign statements handle this.
            // We ensure the logic remains clean by relying on the assign statements for the final flags.
        end
    end

endmodule