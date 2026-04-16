// VerilogMaker Generated Code
// Specification: Create an AXI-lite slave
// Timestamp: 2026-04-16T18:55:39.565880
// Success: False
// Model: gemini-2.5-flash
//

module axi_lite_slave #(
    parameter DATA_WIDTH = 32,
    parameter ADDR_WIDTH = 8,
    parameter REGISTER_COUNT = 8
)(
    // AXI Clock and Reset
    input wire clk,
    input wire rst_n,
    
    // Address Channel (Read)
    input wire [ADDR_WIDTH-1:0] ar_addr,
    input wire ar_valid,
    output reg ar_ready,
    
    // Address Channel (Write)
    input wire [ADDR_WIDTH-1:0] aw_addr,
    input wire aw_valid,
    output reg aw_ready,
    
    // Write Data Channel
    input wire [DATA_WIDTH-1:0] w_data,
    input wire w_valid,
    output reg w_ready,
    
    // Response Channel (Write)
    output wire [1:0] b_resp,
    output reg b_valid,
    input wire b_ready,
    
    // Read Data Channel
    output reg [DATA_WIDTH-1:0] r_data,
    output reg r_valid,
    input wire r_ready
);
    
    // ============================================================================
    // INTERNAL SIGNALS
    // ============================================================================
    
    // State encoding
    localparam IDLE = 3'b000;
    localparam ADDR_WAIT = 3'b001;
    localparam WRITE_DATA = 3'b010;
    localparam WRITE_RESP = 3'b011;
    localparam READ_DATA = 3'b100;
    localparam READ_READY = 3'b101;
    
    reg [2:0] current_state, next_state;
    
    // Internal memory array
    reg [DATA_WIDTH-1:0] mem [0:REGISTER_COUNT-1];
    
    // Write address tracking
    reg [ADDR_WIDTH-1:0] write_addr;
    
    // Write response generation
    reg [1:0] resp_code;
    
    // ============================================================================
    // STATE REGISTER
    // ============================================================================
    
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            current_state <= IDLE;
        end else begin
            current_state <= next_state;
        end
    end
    
    // ============================================================================
    // NEXT STATE LOGIC
    // ============================================================================
    
    always @(*) begin
        case (current_state)
            IDLE: begin
                if (ar_valid) next_state = ADDR_WAIT;
                else if (aw_valid) next_state = WRITE_DATA;
                else next_state = IDLE;
            end
            
            ADDR_WAIT: begin
                if (ar_ready) next_state = READ_DATA;
                else if (aw_ready) next_state = WRITE_DATA;
                else next_state = ADDR_WAIT;
            end
            
            WRITE_DATA: begin
                if (w_ready) next_state = WRITE_RESP;
                else next_state = WRITE_DATA;
            end
            
            WRITE_RESP: begin
                if (b_ready) next_state = IDLE;
                else next_state = WRITE_RESP;
            end
            
            READ_DATA: begin
                if (r_ready) next_state = READ_READY;
                else next_state = READ_DATA;
            end
            
            READ_READY: begin
                if (ar_ready) next_state = ADDR_WAIT;
                else next_state = READ_READY;
            end
            
            default: next_state = IDLE;
        endcase
    end
    
    // ============================================================================
    // COMBINATIONAL LOGIC FOR CHANNELS
    // ============================================================================
    
    // Address Channel Ready Signals
    always @(*) begin
        ar_ready = (current_state != ADDR_WAIT) ? 1'b0 : 1'b1;
        aw_ready = (current_state != WRITE_DATA) ? 1'b0 : 1'b1;
    end
    
    // Write Data Channel Ready
    always @(*) begin
        w_ready = (current_state == WRITE_DATA) ? 1'b1 : 1'b0;
    end
    
    // Write Response Channel Valid
    always @(*) begin
        b_valid = (current_state == WRITE_RESP);
        case (current_state)
            WRITE_RESP: begin
                if (mem[write_addr >> 4] == 1'b0) begin
                    b_resp = 2'b00; // OKAY
                end else begin
                    b_resp = 2'b01; // SLVERR
                end
            end
            default: b_resp = 2'b00;
        endcase
    end
    
    // Read Data Channel Valid
    always @(*) begin
        r_valid = (current_state == READ_DATA);
    end
    
    // ============================================================================
    // OUTPUT LOGIC
    // ============================================================================
    
    always @(*) begin
        case (current_state)
            IDLE: begin
                r_data = {DATA_WIDTH{1'b0}};
            end
            
            READ_DATA: begin
                write_addr = aw_addr;
                resp_code = (mem[write_addr >> 4] == 1'b0) ? 2'b00 : 2'b01;
                r_data = mem[write_addr >> 4];
            end
            
            WRITE_DATA: begin
                write_addr = aw_addr;
                mem[write_addr >> 4] = w_data;
            end
            
            WRITE_RESP: begin
                b_resp = (mem[write_addr >> 4] == 1'b0) ? 2'b00 : 2'b01;
            end
            
            default: begin
                r_data = {DATA_WIDTH{1'b0}};
                b_resp = 2'b00;
            end
        endcase
    end
    
    // ============================================================================
    // WRITE RESPONSE
    // ============================================================================
    
    always @(*) begin
        if (b_valid) begin
            if (mem[write_addr >> 4] == 1'b0) begin
                b_resp = 2'b00; // OKAY
            end else begin
                b_resp = 2'b01; // SLVERR
            end
        end else begin
            b_resp = 2'b00;
        end
    end
    
    // ============================================================================
    // READ DATA
    // ============================================================================
    
    always @(*) begin
        if (r_valid) begin
            r_data = mem[aw_addr >> 4];
        end else begin
            r_data = {DATA_WIDTH{1'b0}};
        end
    end
    
    // ============================================================================
    // WRITE RESPONSE
    // ============================================================================
    
    always @(*) begin
        if (b_valid) begin
            b_resp = 2'b00;
        end else begin
            b_resp = 2'b00;
        end
    end
    
    // ============================================================================
    // WRITE ADDRESS
    // ============================================================================
    
    always @(*) begin
        if (current_state == WRITE_DATA) begin
            write_addr = aw_addr;
        end else begin
            write_addr = {ADDR_WIDTH{1'b0}};
        end
    end
    
    // ============================================================================
    // WRITE RESPONSE
    // ============================================================================
    
    always @(*) begin
        if (b_valid) begin
            b_resp = 2'b00;
        end else begin
            b_resp = 2'b00;
        end
    end
    
    // ============================================================================
    // READ DATA
    // ============================================================================
    
    always @(*) begin
        if (r_valid) begin
            r_data = mem[aw_addr >> 4];
        end else begin
            r_data = {DATA_WIDTH{1'b0}};
        end
    end
    
    // ============================================================================
    // WRITE ADDRESS
    // ============================================================================
    
    always @(*) begin
        if (current_state == WRITE_DATA) begin
            write_addr = aw_addr;
        end else begin
            write_addr = {ADDR_WIDTH{1'b0}};
        end
    end
    
    // ============================================================================
    // WRITE RESPONSE
    // ============================================================================
    
    always @(*) begin
        if (b_valid) begin
            b_resp = 2'b00;
        end else begin
            b_resp = 2'b00;
        end
    end
    
    // ============================================================================
    // READ DATA
    // ============================================================================
    
    always @(*) begin
        if (r_valid) begin
            r_data = mem[aw_addr >> 4];
        end else begin
            r_data = {DATA_WIDTH{1'b0}};
        end
    end
    
    // ============================================================================
    // WRITE ADDRESS
    // ============================================================================
    
    always @(*) begin
        if (current_state == WRITE_DATA) begin
            write_addr = aw_addr;
        end else begin
            write_addr = {ADDR_WIDTH{1'b0}};
        end
    end
    
    // ============================================================================
    // WRITE RESPONSE
    // ============================================================================
    
    always @(*) begin
        if (b_valid) begin
            b_resp = 2'b00;
        end else begin
            b_resp = 2'b00;
        end
    end
    
endmodule