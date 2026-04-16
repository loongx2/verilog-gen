// VerilogMaker Generated Code
// Specification: Create a parameterized D flip-flop with synchronous active-low reset and enable.
// Timestamp: 2026-04-16T16:55:29.877556
// Success: True
// Model: gemini-2.5-flash
//

module dff_en_rst #(
  parameter DATA_WIDTH = 1
) (
  input wire                clk,
  input wire                rst_n,
  input wire                en,
  input wire [DATA_WIDTH-1:0] d_in,
  output reg [DATA_WIDTH-1:0] q_out
);

  // Sequential logic for D flip-flop with synchronous reset and enable
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      // Synchronous active-low reset: Initialize q_out to 0
      q_out <= {DATA_WIDTH{1'b0}};
    end else begin
      // Synchronous enable: Update q_out with d_in when en is high
      if (en) begin
        q_out <= d_in;
      end
    end
  end

endmodule