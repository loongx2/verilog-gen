// VerilogMaker Generated Code
// Specification: Create a parameterized D flip-flop with synchronous active-low reset and enable.
// Timestamp: 2026-04-16T15:46:55.638366
// Success: True
// Model: gemini-2.5-flash
//

module dff_en_rst #(
  parameter WIDTH = 8
) (
  input             clk,
  input             rst_n,
  input             en,
  input  [WIDTH-1:0] d_in,
  output [WIDTH-1:0] q_out
);

  reg [WIDTH-1:0] q_reg;

  // Sequential logic for the DFF with synchronous reset and enable
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      // Synchronous active-low reset: initialize to all zeros
      q_reg <= {WIDTH{1'b0}};
    end else if (en) begin
      // If enable is high, latch the input data
      q_reg <= d_in;
    end
    // If enable is low, q_reg holds its current value (no assignment needed)
  end

  // Assign the register output to the module output port
  assign q_out = q_reg;

endmodule