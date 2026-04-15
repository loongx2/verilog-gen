// VerilogMaker Generated Code
// Specification: Create an 8-bit serial-in serial-out shift register with enable, synchronous active-low reset.
// Timestamp: 2026-04-15T22:00:28.938127
// Success: True
// Model: gemma4:e4b
//

module serial_shift_register (
    input clk,
    input rst_n,      // Active-low synchronous reset
    input en,          // Enable signal
    input data_in,     // Serial data input bit
    output data_out    // Serial data output bit (LSB shifted out)
);

    // Parameters definition (optional but good practice)
    localparam WIDTH = 8;

    // Internal register to hold the 8-bit state
    reg [WIDTH-1:0] q;

    // Combinational assignment for the output
    // We assume the LSB (q[0]) is the bit shifted out serially.
    assign data_out = q[0];

    // Sequential logic block for the shift register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Synchronous reset: Initialize all bits to 0
            q <= {WIDTH{1'b0}};
        end else begin
            if (en) begin
                // Shifting occurs only when enabled.
                // Implementation: Left shift (MSB loads data_in, LSB shifts out).
                // q_next[7] = data_in
                // q_next[i] = q[i-1] for i=1 to 7
                q <= {data_in, q[WIDTH-2:0]};
            end else begin
                // Hold state when disabled
                q <= q;
            end
        end
    end

endmodule