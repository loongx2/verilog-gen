// VerilogMaker Generated Code
// Specification: Create a 4-bit counter
// Timestamp: 2026-04-15T21:51:09.065891
// Success: True
// Model: gemma4:e4b
//

module counter #(
    parameter WIDTH = 4,
    parameter MAX_VAL = 15
)(
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [WIDTH-1:0] count,
    output reg overflow
);
    // Synchronous counter logic
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Reset state
            count <= {WIDTH{1'b0}};
            overflow <= 1'b0;
        end else if (enable) begin
            if (count == MAX_VAL) begin
                // Overflow detected: Wrap around and assert overflow flag
                count <= {WIDTH{1'b0}};
                overflow <= 1'b1;
            end else begin
                // Normal increment
                count <= count + 1;
                overflow <= 1'b0;
            end
        end else begin
            // Hold state when enable is low
            count <= count;
            overflow <= 1'b0; // Clear overflow when not counting
        end
    end
endmodule