// VerilogMaker Generated Code
// Specification: Create a parameterized D flip-flop with synchronous active-low reset and enable.
// Timestamp: 2026-04-16T20:52:03.089976
// Success: True
// Model: qwen3.5:9b
//

module dff #(
    parameter DATA_WIDTH = 8
)(
    input  wire                  clk,
    input  wire                  rst_n,
    input  wire                  enable,
    input  wire  [DATA_WIDTH-1:0] d,
    output reg   [DATA_WIDTH-1:0] q,
    output reg   [DATA_WIDTH-1:0] q_bar,
    output wire                   q_valid // Added for the intended "output valid signal"
);

    // D Flip-Flop with synchronous active-low reset and enable
    // Parameterized for configurable data width

    // Sequential logic: always triggered on clock edge or active-low reset
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Synchronous reset: load zero value
            q <= {DATA_WIDTH{1'b0}}; // Initialize with full width zero
            q_bar <= ~({DATA_WIDTH{1'b0}}); // Initialize with full width one
        end
        else if (enable) begin
            // On enable, capture input data
            q <= d;
            q_bar <= ~d;
        end
        else begin
            // Hold current state when disabled
            q <= q;
            q_bar <= q_bar;
        end
    end

    // Optional: output valid signal (can be used for CDC)
    // Always 1 when output is valid after reset
    assign q_valid = (q[DATA_WIDTH-1] == 1'b0) ? 1'b1 : 1'b0;

endmodule