// VerilogMaker Generated Code
// Specification: Create a 4-bit counter
// Timestamp: 2026-04-15T21:56:22.537655
// Success: True
// Model: gemma4:e4b
//

module counter #(
    parameter WIDTH = 4
)(
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [WIDTH-1:0] count,
    output reg overflow
);
    // Synthesis notes:
    // - Uses active-low reset (rst_n).
    // - Uses non-blocking assignments for sequential logic.
    // - The counter rolls over from (2^W - 1) to 0, asserting 'overflow' on rollover.

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Reset state
            count <= {WIDTH{1'b0}};
            overflow <= 1'b0;
        end else if (enable) begin
            // Check for overflow condition (count reaches 2^W - 1)
            if (count == {WIDTH{1'b1}}) begin
                // Rollover occurred
                count <= {WIDTH{1'b0}}; // Wraps to 0
                overflow <= 1'b1;      // Assert overflow
            end else begin
                // Normal increment
                count <= count + 1;
                overflow <= 1'b0;      // No overflow
            end
        end else begin
            // Hold state if not enabled
            count <= count;
            overflow <= 1'b0;
        end
    end
endmodule