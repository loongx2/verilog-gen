// VerilogMaker Generated Code
// Specification: Create a 2-to-1 multiplexer with 8-bit inputs and a select signal.
// Timestamp: 2026-04-16T20:51:02.583247
// Success: True
// Model: qwen3.5:9b
//

module mux2to1 #(
    parameter WIDTH = 8
)(
    input wire [WIDTH-1:0] data_in_0,
    input wire [WIDTH-1:0] data_in_1,
    input wire sel,
    output wire [WIDTH-1:0] data_out
);
    reg [WIDTH-1:0] data_out_r;

    assign data_out = data_out_r;

    always @(*) begin
        case (sel)
            1'b0: data_out_r = data_in_0;
            1'b1: data_out_r = data_in_1;
            default: data_out_r = {WIDTH{1'b0}};
        endcase
    end
endmodule