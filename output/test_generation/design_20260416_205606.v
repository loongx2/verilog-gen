// VerilogMaker Generated Code
// Specification: Create an I2C master controller module with the following interface and behavior:
- Parameters: SCL_CLOCK_DIV (default 250 for 100kHz from 25MHz clock)
- Ports: clk, rst_n (synchronous active-low reset), i2c_scl (inout), i2c_sda (inout), start (input), stop (input), addr (7-bit input), rw (1-bit input for read/write), tx_data (8-bit input), rx_data (8-bit output), done (output), ack (output), error (output for NAK detection)
- Implement standard I2C protocol: start condition, 7-bit address + R/W bit, data transfer with ACK/NAK handling, stop condition
- Use synchronous active-low reset, non-blocking assignments for sequential logic, and parameter-based SCL clock generation
// Timestamp: 2026-04-16T20:52:41.853087
// Success: False
// Model: qwen3.5:9b
//

module i2c_master #(
    parameter SCL_CLOCK_DIV = 250  // Clock divider for 100kHz from 25MHz clock
)(
    input wire clk,
    input wire rst_n,
    inout wire i2c_scl,
    inout wire i2c_sda,
    input wire start,
    input wire stop,
    input wire [6:0] addr,
    input wire rw,
    input wire [7:0] tx_data,
    output reg [7:0] rx_data,
    output reg done,
    output reg ack,
    output reg error
);
    
    // State encoding
    parameter IDLE = 3'b000;
    parameter START = 3'b001;
    parameter ADDR = 3'b010;
    parameter DATA_TX = 3'b011;
    parameter DATA_RX = 3'b100;
    parameter ACK = 3'b101;
    parameter STOP = 3'b110;
    parameter ERROR = 3'b111;
    
    // Internal signals
    reg [2:0] current_state, next_state;
    reg [31:0] scl_counter;
    reg [7:0] tx_data_reg;
    reg [7:0] rx_data_reg;
    reg data_valid;
    reg scl_high;
    reg sda_high;
    reg ack_received;
    reg addr_sent;
    
    // Output control
    reg scl_out;
    reg sda_out;
    
    // Generate SCL clock output
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            scl_counter <= {1{32'b0}};
        end else begin
            if (scl_counter == (SCL_CLOCK_DIV - 1)) begin
                scl_counter <= {1{32'b0}};
            end else begin
                scl_counter <= scl_counter + 1;
            end
        end
    end
    
    assign scl_high = (scl_counter == (SCL_CLOCK_DIV - 1));
    
    // I2C state register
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
            IDLE: begin
                if (start && !scl_high && i2c_scl == 1'b1) begin
                    next_state = START;
                end else begin
                    next_state = IDLE;
                end
            end
            START: begin
                if (scl_high) begin
                    next_state = ADDR;
                end else begin
                    next_state = START;
                end
            end
            ADDR: begin
                if (scl_high && sda_high) begin
                    next_state = ACK;
                end else if (scl_high && sda_low) begin
                    next_state = ADDR;
                end else if (scl_high && sda_high && !sda_out) begin
                    next_state = STOP;
                end else begin
                    next_state = ADDR;
                end
            end
            DATA_TX: begin
                if (scl_high && sda_high) begin
                    if (!sda_out) begin
                        next_state = ACK;
                    end else begin
                        next_state = DATA_TX;
                    end
                end else if (scl_high && sda_low) begin
                    next_state = DATA_RX;
                end else begin
                    next_state = DATA_TX;
                end
            end
            DATA_RX: begin
                if (scl_high && sda_high) begin
                    next_state = ACK;
                end else if (scl_high && sda_low) begin
                    next_state = DATA_RX;
                end else if (scl_high && sda_high && !sda_out) begin
                    next_state = STOP;
                end else begin
                    next_state = DATA_RX;
                end
            end
            ACK: begin
                if (scl_high) begin
                    next_state = STOP;
                end else begin
                    next_state = ACK;
                end
            end
            STOP: begin
                if (scl_high && !sda_high) begin
                    next_state = IDLE;
                end else begin
                    next_state = STOP;
                end
            end
            ERROR: begin
                next_state = IDLE;
            end
            default: begin
                next_state = IDLE;
            end
        endcase
    end
    
    // SDA output logic (open-drain with pull-up)
    always @(*) begin
        if (current_state == START) begin
            sda_out = 1'b0;  // Start condition: pull low
        end else if (current_state == STOP) begin
            sda_out = 1'b0;  // Stop condition: pull low
        end else begin
            sda_out = 1'b1;  // High impedance (let pull-up drive)
        end
    end
    
    // SCL output logic
    always @(*) begin
        scl_out = scl_high;
    end
    
    // Assign I2C bus outputs
    assign i2c_scl = scl_out;
    assign i2c_sda = sda_out;
    
    // ACK detection
    always @(*) begin
        ack = 1'b0;
        if (current_state == ACK) begin
            ack = sda_high;
        end
    end
    
    // Error detection
    always @(*) begin
        error = 1'b0;
        if (current_state == ERROR) begin
            error = 1'b1;
        end
    end
    
    // Data output
    always @(*) begin
        rx_data = 8'b0;
        if (current_state == DATA_RX && sda_high && scl_high) begin
            rx_data = rx_data_reg;
        end
    end
    
    // Done signal
    always @(*) begin
        done = 1'b0;
        if (current_state == IDLE) begin
            done = 1'b0;
        end else if (current_state == STOP) begin
            done = 1'b1;
        end
    end
    
    // Data transmission register
    always @(*) begin
        tx_data_reg = tx_data;
        if (current_state == DATA_TX) begin
            // Shift data out
            if (scl_high && sda_high) begin
                tx_data_reg = tx_data_reg >> 1;
            end
        end
    end
    
    // SDA input sampling for data reception
    always @(*) begin
        sda_high = i2c_sda;
        data_valid = 1'b0;
        if (current_state == DATA_RX && scl_high && sda_high) begin
            rx_data_reg = i2c_sda;
            data_valid = 1'b1;
        end
    end
    
    // Reset all registers
    always @(*) begin
        rx_data_reg = 8'b0;
        ack_received = 1'b0;
        addr_sent = 1'b0;
    end
    
    // Output assignments
    assign ack = ack;
    assign done = done;
    assign error = error;
    
    // SDA input sampling during clock low period
    always @(*) begin
        sda_high = i2c_sda;
    end
    
    // Data reception logic
    always @(*) begin
        if (current_state == DATA_RX && scl_high) begin
            rx_data = i2c_sda;
        end
    end
    
endmodule