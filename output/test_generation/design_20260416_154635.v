// VerilogMaker Generated Code
// Specification: Create a 4-bit up counter with synchronous reset, enable signal, and overflow output. Use active-low reset (rst_n).
// Timestamp: 2026-04-16T15:46:28.536012
// Success: True
// Model: gemini-2.5-flash
//

module counter_4bit #(
    parameter WIDTH = 4
)(
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [WIDTH-1:0] count,
    output reg overflow
);

    // Internal parameter for maximum count value
    localparam MAX_COUNT = {WIDTH{1'b1}}; // All ones for a WIDTH-bit counter

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Synchronous active-low reset
            count <= {WIDTH{1'b0}}; // Initialize count to 0
            overflow <= 1'b0;       // Clear overflow flag
        end else if (enable) begin
            // Increment logic if enable is high
            if (count == MAX_COUNT) begin
                // Counter reached maximum value, wrap around to 0
                count <= {WIDTH{1'b0}};
                overflow <= 1'b1; // Assert overflow
            end else begin
                // Increment counter
                count <= count + 1;
                overflow <= 1'b0; // Clear overflow
            end
        end else begin
            // If not enabled, hold current value and clear overflow
            count <= count;
            overflow <= 1'b0;
        end
    end

endmodule