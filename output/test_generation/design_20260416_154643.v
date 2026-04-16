// VerilogMaker Generated Code
// Specification: Create an 8-bit serial-in serial-out shift register with enable, synchronous active-low reset.
// Timestamp: 2026-04-16T15:46:35.463431
// Success: True
// Model: gemini-2.5-flash
//

module siso_shift_reg #(
  parameter DATA_WIDTH = 8
) (
  input             clk,
  input             rst_n,
  input             ena,
  input             ser_in,
  output            ser_out
);

  // Internal register for the shift register
  reg [DATA_WIDTH-1:0] shift_reg;

  // Serial output is the LSB of the shift register
  assign ser_out = shift_reg[0];

  // Sequential logic for the shift register
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      // Active-low synchronous reset: Clear the shift register
      shift_reg <= {DATA_WIDTH{1'b0}}; // Initialize all bits to 0
    end else if (ena) begin
      // If enable is active, shift data
      // ser_in enters the MSB (DATA_WIDTH-1)
      // All other bits shift one position to the right
      // The LSB (0) is shifted out
      shift_reg <= {ser_in, shift_reg[DATA_WIDTH-1:1]};
    end
    // If ena is not active, shift_reg retains its current value (no change)
  end

endmodule