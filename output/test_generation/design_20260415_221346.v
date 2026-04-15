// VerilogMaker Generated Code
// Specification: Create a parameterized D flip-flop with synchronous active-low reset and enable.
// Timestamp: 2026-04-15T22:13:18.335600
// Success: True
// Model: gemma4:e4b
//

module dff #(
    parameter WIDTH = 1
) (
    input wire clk,
    input wire rst_n, // Active-low synchronous reset
    input wire en,    // Enable signal
    input wire [WIDTH-1:0] d_in,
    output reg [WIDTH-1:0] q
);

// Sequential logic implementation
// Triggered by positive clock edge or negative reset edge
always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        // Synchronous Reset: Set output to 0
        q <= {WIDTH{1'b0}};
    end else if (!en) begin
        // Hold state: q retains its value
        q <= q;
    end else begin
        // Normal operation: Load d_in
        q <= d_in;
    end
end

endmodule