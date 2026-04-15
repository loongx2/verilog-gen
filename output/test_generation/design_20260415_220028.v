// VerilogMaker Generated Code
// Specification: Create a 4-bit up counter with synchronous reset, enable signal, and overflow output. Use active-low reset (rst_n).
// Timestamp: 2026-04-15T21:59:46.702857
// Success: True
// Model: gemma4:e4b
//

module up_counter_4bit #(
    parameter WIDTH = 4
) (
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [WIDTH-1:0] count,
    output reg overflow
);

    // State initialization is handled within the always block structure.

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Asynchronous reset handling
            count <= {WIDTH{1'b0}};
            overflow <= 1'b0;
        end else begin
            // Synchronous logic
            if (!enable) begin
                // Hold state when disabled
                count <= count;
                overflow <= 1'b0; // Reset overflow when not counting
            end else begin
                // Check for impending overflow (count == 2^WIDTH - 1)
                if (count == {WIDTH{1'b1}}) begin
                    // Overflow condition detected
                    count <= {WIDTH{1'b0}}; // Wrap around to 0
                    overflow <= 1'b1;
                end else begin
                    // Normal increment
                    count <= count + 1'b1;
                    overflow <= 1'b0;
                end
            end
        end
    end

endmodule