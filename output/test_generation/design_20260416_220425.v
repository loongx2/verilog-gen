// VerilogMaker Generated Code
// Specification: Create a 4-bit up counter with synchronous reset, enable signal, and overflow output. Use active-low reset (rst_n).
// Timestamp: 2026-04-16T22:03:56.524906
// Success: True
// Model: qwen3.5:9b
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

    // State encoding for counter
    localparam [WIDTH-1:0] MAX_VAL = {WIDTH{1'b1}} - 1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count   <= {WIDTH{1'b0}};
            overflow <= 1'b0;
        end else if (enable) begin
            if (count == MAX_VAL) begin
                count   <= {WIDTH{1'b0}};
                overflow <= 1'b1;
            end else begin
                count   <= count + 1;
                overflow <= 1'b0;
            end
        end else begin
            count   <= count;
            overflow <= 1'b0;
        end
    end

endmodule