// VerilogMaker Generated Code
// Specification: Create a parameterized D flip-flop with synchronous active-low reset and enable.
// Timestamp: 2026-04-16T21:48:19.435592
// Success: True
// Model: qwen3.5:9b
//

module dff_sync_en #(
    parameter WIDTH = 8
) (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               en,
    input  wire  [WIDTH-1:0]  d,
    output reg  [WIDTH-1:0]  q
);

    // Synchronous register with enable and active-low reset
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            q <= '0;
        end else if (en) begin
            q <= d;
        end
    end

endmodule