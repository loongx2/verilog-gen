`timescale 1ns/1ps
/**
 * Simple I2C master controller — working reference implementation.
 * 7-bit addressing, 400 kHz fast mode, active-low async reset.
 * Implements write and read byte transactions with ACK/NACK detection.
 */
module i2c_master_ctrl (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        cmd_valid,
    input  wire        cmd_read,
    input  wire [6:0]  cmd_addr,
    input  wire [7:0]  cmd_wdata,
    output reg         cmd_ready,
    output reg  [7:0]  cmd_rdata,
    output reg         rdata_valid,
    output reg         busy,
    output reg         missed_ack,
    input  wire        scl_i,
    output wire        scl_o,
    input  wire        sda_i,
    output wire        sda_o,
    input  wire [15:0] prescale
);

    // Open-drain outputs
    reg scl_oe;
    reg sda_oe;
    assign scl_o = scl_oe ? 1'b0 : 1'bz;
    assign sda_o = sda_oe ? 1'b0 : 1'bz;

    // FSM states
    localparam ST_IDLE      = 4'd0;
    localparam ST_START     = 4'd1;
    localparam ST_ADDR      = 4'd2;
    localparam ST_ADDR_ACK  = 4'd3;
    localparam ST_DATA_TX   = 4'd4;
    localparam ST_DATA_ACK  = 4'd5;
    localparam ST_DATA_RX   = 4'd6;
    localparam ST_RX_ACK    = 4'd7;
    localparam ST_STOP      = 4'd8;
    localparam ST_WAIT_SCL  = 4'd9;

    reg [3:0] state, next_state;

    // Control registers
    reg        start_cond;
    reg        stop_cond;
    reg  [6:0] addr;
    reg        read_op;
    reg  [7:0] tx_byte;
    reg  [7:0] rx_byte;
    reg  [2:0] bit_cnt;
    reg [15:0] scl_cnt;
    reg scl_phase;  // 0=high phase, 1=low phase

    // SCL generation - simple toggle-based approach

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            scl_cnt <= 16'd0;
            scl_phase <= 1'b0;
            scl_oe <= 1'b0;
        end else if (state == ST_IDLE) begin
            scl_cnt <= 16'd0;
            scl_phase <= 1'b0;
            scl_oe <= 1'b0;
        end else if (state == ST_WAIT_SCL) begin
            scl_cnt <= 16'd0;
        end else begin
            if (scl_cnt < prescale) begin
                scl_cnt <= scl_cnt + 1;
            end else begin
                scl_cnt <= 16'd1;
                scl_phase <= ~scl_phase;
            end
            // Drive SCL low during low phase, release during high phase
            scl_oe <= scl_phase;
        end
    end

    // Sample SCL high/low for FSM transitions
    wire scl_high_sample = (scl_phase == 1'b0) && (scl_cnt > 16'd1);
    wire scl_low_sample  = (scl_phase == 1'b1);

    // FSM transition logic
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= ST_IDLE;
            cmd_ready <= 1'b0;
            rdata_valid <= 1'b0;
            busy <= 1'b0;
            missed_ack <= 1'b0;
            sda_oe <= 1'b0;
            start_cond <= 1'b0;
            stop_cond <= 1'b0;
            read_op <= 1'b0;
            bit_cnt <= 3'd0;
        end else begin
            // Default assignments
            cmd_ready <= 1'b0;
            rdata_valid <= 1'b0;
            next_state = state;

            case (state)
                ST_IDLE: begin
                    busy <= 1'b0;
                    missed_ack <= 1'b0;
                    if (cmd_valid) begin
                        busy <= 1'b1;
                        addr <= cmd_addr;
                        read_op <= cmd_read;
                        tx_byte <= cmd_wdata;
                        next_state = ST_START;
                        sda_oe <= 1'b1;  // START condition: SDA falls while SCL high
                    end
                end

                ST_START: begin
                    if (scl_low_sample) begin
                        next_state = ST_ADDR;
                        bit_cnt <= 3'd6;
                        sda_oe <= addr[6];
                    end
                end

                ST_ADDR: begin
                    if (scl_low_sample) begin
                        if (bit_cnt == 3'd0) begin
                            next_state = ST_ADDR_ACK;
                            sda_oe <= 1'b0;  // Release SDA for ACK
                        end else begin
                            bit_cnt <= bit_cnt - 1;
                            sda_oe <= addr[bit_cnt-1];
                        end
                    end
                end

                ST_ADDR_ACK: begin
                    if (scl_high_sample && sda_i) begin
                        // NACK detected during SCL high
                        missed_ack <= 1'b1;
                        next_state = ST_STOP;
                        sda_oe <= 1'b0;
                    end else if (scl_high_sample && !sda_i) begin
                        // ACK detected during SCL high
                        if (read_op) begin
                            next_state = ST_DATA_RX;
                            bit_cnt <= 3'd7;
                            rx_byte <= 8'd0;
                            sda_oe <= 1'b0;  // Slave drives SDA
                        end else begin
                            next_state = ST_DATA_TX;
                            bit_cnt <= 3'd7;
                            sda_oe <= tx_byte[7];
                        end
                    end
                    // If scl_low, stay in ST_ADDR_ACK waiting for SCL high
                end

                ST_DATA_TX: begin
                    if (scl_low_sample) begin
                        if (bit_cnt == 3'd0) begin
                            next_state = ST_DATA_ACK;
                            sda_oe <= 1'b0;  // Release for ACK
                        end else begin
                            bit_cnt <= bit_cnt - 1;
                            sda_oe <= tx_byte[bit_cnt-1];
                        end
                    end
                end

                ST_DATA_ACK: begin
                    if (scl_high_sample && sda_i) begin
                        missed_ack <= 1'b1;
                        next_state = ST_STOP;
                    end else if (scl_low_sample) begin
                        next_state = ST_STOP;
                    end
                end

                ST_DATA_RX: begin
                    if (scl_high_sample) begin
                        rx_byte <= {rx_byte[6:0], sda_i};
                    end
                    if (scl_low_sample) begin
                        if (bit_cnt == 3'd0) begin
                            next_state = ST_RX_ACK;
                            sda_oe <= 1'b0;  // Will ACK or NACK
                        end else begin
                            bit_cnt <= bit_cnt - 1;
                        end
                    end
                end

                ST_RX_ACK: begin
                    if (scl_low_sample) begin
                        cmd_rdata <= rx_byte;
                        rdata_valid <= 1'b1;
                        next_state = ST_STOP;
                    end
                end

                ST_STOP: begin
                    sda_oe <= 1'b1;  // STOP: SDA rises while SCL high
                    if (scl_low_sample) begin
                        next_state = ST_IDLE;
                        cmd_ready <= 1'b1;
                        busy <= 1'b0;
                        sda_oe <= 1'b0;
                    end
                end

                default: begin
                    next_state = ST_IDLE;
                    busy <= 1'b0;
                end
            endcase

            state <= next_state;
        end
    end

endmodule
