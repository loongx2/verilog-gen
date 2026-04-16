// VerilogMaker Generated Code
// Specification: Create an 8-bit serial-in serial-out shift register with enable, synchronous active-low reset.
// Timestamp: 2026-04-16T16:55:09.398122
// Success: True
// Model: gemini-2.5-flash
//

module siso_shift_reg
#(
    parameter WIDTH = 8
)
(
    input               clk,
    input               rst_n,      // Synchronous active-low reset
    input               en,         // Shift enable
    input               data_in,    // Serial input
    output              data_out    // Serial output
);

// Internal register to hold the shift register data
reg [WIDTH-1:0] shift_reg;

// Assign the MSB of the shift register to the serial output
assign data_out = shift_reg[WIDTH-1];

// Sequential logic for the shift register
always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        // On active-low reset, clear the shift register
        shift_reg <= {WIDTH{1'b0}};
    end else begin
        if (en) begin
            // On enable, shift the data
            // data_in enters the LSB (bit 0)
            // Existing bits shift left (towards MSB)
            shift_reg <= {shift_reg[WIDTH-2:0], data_in};
        end
        // If 'en' is low, the shift register holds its current value
    end
end

endmodule