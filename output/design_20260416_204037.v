// VerilogMaker Generated Code
// Specification: Create an AXI-lite slave
// Timestamp: 2026-04-16T20:38:35.367888
// Success: True
// Model: gemini-2.5-flash
//

module axi_lite_slave #(
    parameter DATA_WIDTH = 32,
    parameter ADDR_WIDTH = 8,
    parameter MEM_DEPTH = 256
)(
    // ACLK - Clock signal
    input wire aclk,
    // ARST_N - Active-low reset
    input wire arst_n,
    // Read address
    input wire [ADDR_WIDTH-1:0] araddr,
    // Read address valid
    input wire arvalid,
    // Read address ready
    output reg arready,
    // Read data
    output reg [DATA_WIDTH-1:0] rdata,
    // Read data valid
    output reg rvalid,
    // Read data ready
    input wire rready,
    // Write address
    input wire [ADDR_WIDTH-1:0] awaddr,
    // Write address valid
    input wire awvalid,
    // Write address ready
    output reg awready,
    // Write data
    input wire [DATA_WIDTH-1:0] wdata,
    // Write data valid
    input wire wvalid,
    // Write data ready
    output reg wready,
    // Write response
    output reg [1:0] bresp,
    // Write response valid
    output reg bvalid,
    // Write response ready
    input wire bready
);
    // Internal state register
    reg [1:0] read_state, write_state, next_read_state, next_write_state;
    // Internal memory array
    reg [DATA_WIDTH-1:0] mem [MEM_DEPTH-1:0];
    // Write buffer register (not used, but kept for consistency)
    reg [DATA_WIDTH-1:0] wbuffer [MEM_DEPTH-1:0];
    // Write pointer
    reg [ADDR_WIDTH-1:0] write_ptr;
    // Write enable (not used, but kept for consistency)
    reg write_enable;
    // Read response
    localparam OKAY = 2'b00;
    localparam EXOK = 2'b01;
    localparam ERR  = 2'b10;
    localparam SLVERR = 2'b11;
    
    // Read state machine
    localparam IDLE_READ = 2'b00;
    localparam READ_DATA = 2'b01;
    
    // Write state machine
    localparam IDLE_WRITE = 2'b00;
    localparam WRITE_DATA = 2'b01;
    
    // Read next state logic
    always @(*) begin
        next_read_state = IDLE_READ;
        case (read_state)
            IDLE_READ: begin
                if (arvalid)
                    next_read_state = READ_DATA;
                else
                    next_read_state = IDLE_READ;
            end
            READ_DATA: begin
                if (rready)
                    next_read_state = IDLE_READ;
                else
                    next_read_state = READ_DATA;
            end
            default: next_read_state = IDLE_READ;
        endcase
    end
    
    // Write next state logic
    always @(*) begin
        next_write_state = IDLE_WRITE;
        case (write_state)
            IDLE_WRITE: begin
                if (awvalid)
                    next_write_state = WRITE_DATA;
                else
                    next_write_state = IDLE_WRITE;
            end
            WRITE_DATA: begin
                if (bready)
                    next_write_state = IDLE_WRITE;
                else
                    next_write_state = WRITE_DATA;
            end
            default: next_write_state = IDLE_WRITE;
        endcase
    end
    
    // Read state register
    always @(posedge aclk or negedge arst_n) begin
        if (!arst_n)
            read_state <= IDLE_READ;
        else
            read_state <= next_read_state;
    end
    
    // Write state register
    always @(posedge aclk or negedge arst_n) begin
        if (!arst_n)
            write_state <= IDLE_WRITE;
        else
            write_state <= next_write_state;
    end
    
    // Read address ready
    always @(posedge aclk or negedge arst_n) begin
        if (!arst_n)
            arready <= 1'b1;
        else if (read_state == IDLE_READ)
            arready <= 1'b1;
        else
            arready <= 1'b0;
    end
    
    // Read data valid
    always @(posedge aclk or negedge arst_n) begin
        if (!arst_n)
            rvalid <= 1'b0;
        else if (read_state == READ_DATA)
            rvalid <= 1'b1;
        else
            rvalid <= 1'b0;
    end
    
    // Read data output
    always @(*) begin
        if (read_state == READ_DATA)
            rdata = mem[araddr[ADDR_WIDTH-1:0]];
        else
            rdata = {DATA_WIDTH{1'b0}};
    end
    
    // Write address ready
    always @(posedge aclk or negedge arst_n) begin
        if (!arst_n)
            awready <= 1'b1;
        else if (write_state == IDLE_WRITE)
            awready <= 1'b1;
        else
            awready <= 1'b0;
    end
    
    // Write data ready
    always @(*) begin
        wready = (write_state == WRITE_DATA) ? 1'b0 : 1'b1;
    end
    
    // Write response valid
    always @(posedge aclk or negedge arst_n) begin
        if (!arst_n)
            bvalid <= 1'b0;
        else if (write_state == WRITE_DATA)
            bvalid <= 1'b1;
        else
            bvalid <= 1'b0;
    end
    
    // Write response
    always @(*) begin
        if (write_state == WRITE_DATA)
            bresp = OKAY;
        else
            bresp = {2'b0};
    end
    
    // Write buffer store
    always @(*) begin
        if (write_state == WRITE_DATA && awvalid && wvalid)
            mem[awaddr[ADDR_WIDTH-1:0]] = wdata;
    end
    
    // Write pointer increment
    always @(*) begin
        if (write_state == WRITE_DATA && awvalid && wvalid)
            write_ptr = awaddr[ADDR_WIDTH-1:0];
    end
endmodule