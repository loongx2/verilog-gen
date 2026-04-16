// VerilogMaker Generated Code
// Specification: Create an AXI-lite slave
// Timestamp: 2026-04-16T19:13:13.262926
// Success: True
// Model: gemini-2.5-flash
//

module axi_lite_slave #(
    parameter DATA_WIDTH = 32,
    parameter ADDR_WIDTH = 10,
    parameter ADDR_RANGE = (2**ADDR_WIDTH) - 1
)(
    input wire clk,
    input wire rst_n,
    // Address channel (Read)
    input wire [ADDR_WIDTH-1:0] ar_addr,
    input wire ar_valid,
    output reg ar_ready,
    // Address channel (Write)
    input wire [ADDR_WIDTH-1:0] aw_addr,
    input wire aw_valid,
    output reg aw_ready,
    // Write data
    input wire [DATA_WIDTH-1:0] wdata,
    input wire w_valid,
    output reg w_ready,
    // Write response
    output reg [1:0] bresp,
    output reg b_valid,
    input wire b_ready, // Changed from reg to wire
    // Read data
    output reg [DATA_WIDTH-1:0] rdata,
    output reg r_valid,
    input wire r_ready // Changed from reg to wire
);
    // Memory array
    reg [DATA_WIDTH-1:0] mem [0:ADDR_RANGE];
    
    // State encoding for AXI protocol
    localparam IDLE = 2'b00;
    localparam READ = 2'b01;
    localparam WRITE = 2'b10;
    localparam WRITE_RESP = 2'b11;
    
    reg [1:0] current_state, next_state;
    
    // State register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            current_state <= IDLE;
        end else begin
            current_state <= next_state;
        end
    end
    
    // Next state logic
    always @(*) begin
        case (current_state)
            IDLE: next_state = (ar_valid || aw_valid) ? READ : IDLE;
            READ: next_state = (ar_valid && r_ready) ? IDLE : READ;
            WRITE: next_state = (aw_valid && w_ready) ? WRITE_RESP : WRITE;
            WRITE_RESP: next_state = (b_valid && b_ready) ? IDLE : WRITE_RESP;
            default: next_state = IDLE;
        endcase
    end
    
    // Read channel logic
    always @(*) begin
        ar_ready = 1'b0;
        r_valid = 1'b0;
        case (current_state)
            IDLE: begin
                ar_ready = (ar_valid && (ar_addr == 0)) ? 1'b1 : 1'b0;
            end
            READ: begin
                ar_ready = 1'b1;
                r_valid = (ar_valid && (ar_addr == 0)) ? 1'b1 : 1'b0;
                rdata = mem[0];
            end
            WRITE, WRITE_RESP: begin
                ar_ready = 1'b1;
                r_valid = 1'b0;
            end
            default: begin
                ar_ready = 1'b1;
                r_valid = 1'b0;
                rdata = {DATA_WIDTH{1'b0}};
            end
        endcase
    end
    
    // Write channel logic
    always @(*) begin
        aw_ready = 1'b0;
        w_ready = 1'b0;
        b_valid = 1'b0;
        bresp = 2'b00;
        case (current_state)
            IDLE: begin
                aw_ready = (aw_valid && (aw_addr == 0)) ? 1'b1 : 1'b0;
            end
            WRITE: begin
                aw_ready = 1'b1;
                w_ready = (aw_valid && (aw_addr == 0)) ? 1'b1 : 1'b0;
            end
            WRITE_RESP: begin
                aw_ready = 1'b1;
                w_ready = 1'b1;
                b_valid = 1'b1;
                bresp = 2'b00; // OK response
            end
            READ: begin
                aw_ready = 1'b1;
                w_ready = 1'b0;
            end
            default: begin
                aw_ready = 1'b1;
                w_ready = 1'b1;
                b_valid = 1'b0;
                bresp = 2'b00;
            end
        endcase
    end
    
    // Write response (write complete)
    reg next_b_valid; // Moved declaration before its use
    
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            b_valid <= 1'b0;
        end else begin
            b_valid <= next_b_valid;
        end
    end
    
    always @(*) begin
        next_b_valid = 1'b0;
        case (current_state)
            WRITE_RESP: next_b_valid = (b_valid && b_ready) ? 1'b1 : 1'b0;
            default: next_b_valid = 1'b0;
        endcase
    end
    
    // Memory write on clock edge
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Clear memory on reset
        end else begin
            // Write data when write channel is active
            if (aw_valid && aw_ready && w_valid && w_ready && (aw_addr == 0)) begin
                mem[0] <= wdata;
            end
        end
    end
endmodule