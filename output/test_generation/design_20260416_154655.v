// VerilogMaker Generated Code
// Specification: Create a 2-to-1 multiplexer with 8-bit inputs and a select signal.
// Timestamp: 2026-04-16T15:46:52.847058
// Success: True
// Model: gemini-2.5-flash
//

module two_to_one_mux_8bit #(
    parameter DATA_WIDTH = 8
)(
    input wire [DATA_WIDTH-1:0] data_in0,
    input wire [DATA_WIDTH-1:0] data_in1,
    input wire                  select_i,
    output reg  [DATA_WIDTH-1:0] data_out
);

    // Combinational logic for the multiplexer
    always @(*) begin
        if (select_i == 1'b0) begin
            data_out = data_in0;
        end else begin // select_i == 1'b1
            data_out = data_in1;
        end
    end

endmodule