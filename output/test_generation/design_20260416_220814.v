// VerilogMaker Generated Code
// Specification: Create a 2-to-1 multiplexer with 8-bit inputs and a select signal.
// Timestamp: 2026-04-16T22:07:47.956512
// Success: True
// Model: qwen3.5:9b
//

module mux2to1 #(
    parameter DATA_WIDTH = 8
)(
    input wire [DATA_WIDTH-1:0] data_in_0,
    input wire [DATA_WIDTH-1:0] data_in_1,
    input wire select,
    output reg [DATA_WIDTH-1:0] data_out
);
    always @(*) begin
        if (select)
            data_out = data_in_1;
        else
            data_out = data_in_0;
    end
endmodule