// VerilogMaker Generated Code
// Specification: Create a 4-bit up counter with synchronous reset, enable signal, and overflow output. Use active-low reset (rst_n).
// Timestamp: 2026-04-16T16:55:02.886535
// Success: True
// Model: gemini-2.5-flash
//

module up_counter_4bit (
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [3:0] count,
    output reg overflow
);

    // Synchronous sequential logic for counter and overflow
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Reset state: count to 0, overflow to 0
            count <= 4'b0;
            overflow <= 1'b0;
        end else if (enable) begin
            // If enabled, check for overflow condition
            if (count == 4'b1111) begin
                // Overflow: reset count to 0, assert overflow
                count <= 4'b0;
                overflow <= 1'b1;
            end else begin
                // Normal increment: increment count, deassert overflow
                count <= count + 1;
                overflow <= 1'b0;
            end
        end else begin
            // If not enabled, counter holds its value, deassert overflow
            overflow <= 1'b0;
        end
    end

endmodule