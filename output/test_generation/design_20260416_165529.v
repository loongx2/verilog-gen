// VerilogMaker Generated Code
// Specification: Create a 2-to-1 multiplexer with 8-bit inputs and a select signal.
// Timestamp: 2026-04-16T16:55:28.028994
// Success: True
// Model: gemini-2.5-flash
//

module mux_2to1_8bit #(
    parameter DATA_WIDTH = 8
)(
    input wire [DATA_WIDTH-1:0] data_in0,
    input wire [DATA_WIDTH-1:0] data_in1,
    input wire                  select,
    output wire [DATA_WIDTH-1:0] data_out
);

    assign data_out = select ? data_in1 : data_in0;

endmodule