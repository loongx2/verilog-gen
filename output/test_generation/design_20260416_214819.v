// VerilogMaker Generated Code
// Specification: Create a 2-to-1 multiplexer with 8-bit inputs and a select signal.
// Timestamp: 2026-04-16T21:47:41.003403
// Success: True
// Model: qwen3.5:9b
//

module mux2to1 #(
    parameter DATA_WIDTH = 8
)(
    input wire [DATA_WIDTH-1:0] data_in_0,
    input wire [DATA_WIDTH-1:0] data_in_1,
    input wire [0:0] sel,
    output reg [DATA_WIDTH-1:0] data_out
);

    always @(*) begin
        case (sel)
            1'b0: data_out = data_in_0;
            1'b1: data_out = data_in_1;
            default: data_out = {DATA_WIDTH{1'b0}};
        endcase
    end

endmodule