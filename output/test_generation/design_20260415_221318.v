// VerilogMaker Generated Code
// Specification: Create a 2-to-1 multiplexer with 8-bit inputs and a select signal.
// Timestamp: 2026-04-15T22:12:47.618649
// Success: True
// Model: gemma4:e4b
//

module mux_2_to_1 #(
    parameter DATA_WIDTH = 8
) (
    input wire [DATA_WIDTH-1:0] data_in_0,
    input wire [DATA_WIDTH-1:0] data_in_1,
    input wire select,
    output wire [DATA_WIDTH-1:0] data_out
);

    // Combinational logic implementation using conditional assignment
    // data_out = data_in_0 if select is 0, else data_in_1
    assign data_out = select ? data_in_1 : data_in_0;

endmodule