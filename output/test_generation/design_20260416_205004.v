// VerilogMaker Generated Code
// Specification: Create an 8-bit serial-in serial-out shift register with enable, synchronous active-low reset.
// Timestamp: 2026-04-16T20:49:05.762315
// Success: True
// Model: qwen3.5:9b
//

module shift_reg_8bit (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        en,
    input  wire        din,
    output wire        dout
);

    // 8-bit shift register internal state
    reg [7:0] shift_reg;

    // Sequential logic: synchronous reset, enable-controlled shift
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Synchronous active-low reset: clear all bits
            shift_reg <= 8'd0;
        end else if (en) begin
            // Shift right: new data enters at MSB, output from LSB
            shift_reg <= {din, shift_reg[7:1]};
        end
    end

    // Serial output from LSB
    assign dout = shift_reg[0];

endmodule