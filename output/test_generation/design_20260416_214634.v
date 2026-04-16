// VerilogMaker Generated Code
// Specification: Create an 8-bit serial-in serial-out shift register with enable, synchronous active-low reset.
// Timestamp: 2026-04-16T21:29:59.822987
// Success: True
// Model: qwen3.5:9b
//

module shift_reg_8bit_siso (
    input wire clk,
    input wire rst_n,
    input wire enable,
    input wire data_in,
    output wire data_out
);

    // 8-bit shift register array
    reg [7:0] shift_reg;

    // Synchronous process for shift register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            shift_reg <= 8'b0;
        end else if (enable) begin
            shift_reg <= {shift_reg[6:0], data_in};
        end
    end

    // Combinational output logic
    assign data_out = shift_reg[7];

endmodule