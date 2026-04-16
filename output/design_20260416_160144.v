// VerilogMaker Generated Code
// Specification: Create a simple D flip-flop with synchronous active-low reset.
// Timestamp: 2026-04-16T16:01:38.955218
// Success: True
// Model: gemini-2.5-flash
//

module dff_sync_reset
  #(
    parameter DATA_WIDTH = 1
  )
  (
    input  wire                  clk,
    input  wire                  rst_n,
    input  wire [DATA_WIDTH-1:0] d,
    output reg  [DATA_WIDTH-1:0] q
  );

  // Sequential logic for D flip-flop with synchronous active-low reset
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      // Active-low synchronous reset
      q <= {DATA_WIDTH{1'b0}}; // Reset all bits to 0
    end else begin
      // On positive clock edge, update q with d
      q <= d;
    end
  end

endmodule