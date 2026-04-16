// VerilogMaker Generated Code
// Specification: Create a parameterized D flip-flop with synchronous active-low reset and enable.
// Timestamp: 2026-04-16T22:08:14.652507
// Success: True
// Model: qwen3.5:9b
//

module d_ff #(
    parameter DATA_WIDTH = 8
)(
    input  wire                    clk,
    input  wire                   rst_n,
    input  wire                   en,
    input  wire  [DATA_WIDTH-1:0] d,
    output reg [DATA_WIDTH-1:0]   q
);

    // Synchronous D flip-flop with active-low reset and enable
    // On reset: q is set to all 0s
    // On enable: q takes value from d
    // On disable: q holds previous value

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            q <= 0;
        end else if (en) begin
            q <= d;
        end
    end

endmodule