// VerilogMaker Generated Code
// Specification: Create an 8-bit serial-in serial-out shift register with enable, synchronous active-low reset.
// Timestamp: 2026-04-16T22:04:25.688254
// Success: True
// Model: qwen3.5:9b
//

module shift_reg_8bit (
    input wire clk,
    input wire rst_n,
    input wire en,
    input wire data_in,
    output reg [7:0] data_out
);

    // Internal register for serial data
    reg [7:0] shift_reg;

    // Sequential logic with synchronous active-low reset
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Reset all registers to known state
            shift_reg <= 8'h00;
            data_out <= 8'h00;
        end else if (en) begin
            // Shift left and load new bit at LSB
            shift_reg <= {shift_reg[6:0], data_in};
            // Output is the MSB (serial-out)
            data_out <= shift_reg[7];
        end else begin
            // Hold current state when disabled
            shift_reg <= shift_reg;
            data_out <= shift_reg[7];
        end
    end

endmodule