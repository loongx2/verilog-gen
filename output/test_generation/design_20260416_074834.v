// VerilogMaker Generated Code
// Specification: Create an 8-bit serial-in serial-out shift register with enable, synchronous active-low reset.
// Timestamp: 2026-04-16T07:47:29.616735
// Success: True
// Model: qwen3.5:9b
//

module shift_register_8bit (
    input wire clk,
    input wire rst_n,        // active-low synchronous reset
    input wire enable,       // shift enable
    input wire s_in,         // serial input
    output reg [7:0] data_reg,
    output wire s_out        // serial output
);

    // =================================================================
    // Sequential Logic: Shift register with synchronous reset
    // =================================================================
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Initialize register to zero on reset
            data_reg <= 8'h0;
        end else if (enable) begin
            // Shift right: new bit enters at MSB, LSB shifts out
            data_reg <= {s_in, data_reg[7:1]};
        end
    end

    // =================================================================
    // Combinational Logic: Serial output from LSB
    // =================================================================
    assign s_out = data_reg[0];

endmodule