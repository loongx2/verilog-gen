`timescale 1ns/1ps
/**
 * I3C master controller — simplified working reference.
 * Open-drain SCL/SDA with optional push-pull support.
 */
module i3c_master_ctrl (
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
    output wire        ibi_received,
    input  wire        scl_i,
    output wire        scl_o,
    input  wire        sda_i,
    output wire        sda_o,
    output reg         sda_oe,
    output reg         push_pull_en,
    input  wire [15:0] prescale,
    input  wire        use_pp
);

    reg scl_oe;
    assign scl_o = scl_oe ? 1'b0 : 1'bz;
    assign sda_o = (push_pull_en && sda_oe) ? 1'b1 : (sda_oe ? 1'b0 : 1'bz);
    assign ibi_received = 1'b0;  // Simplified: no IBI support

    // Clock counter
    reg [15:0] cnt;
    reg        half_phase;

    // FSM
    localparam [2:0] S_IDLE=0, S_START=1, S_ADDR=2, S_ADDR_ACK=3, S_DATA=4, S_END=5;

    reg [2:0] state;
    reg [6:0] addr;
    reg [7:0] tx_data;
    reg [7:0] rx_data;
    reg [2:0] bit_pos;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state        <= S_IDLE;
            busy         <= 1'b0;
            cmd_ready    <= 1'b1;
            sda_oe       <= 1'b0;
            scl_oe       <= 1'b0;
            push_pull_en <= 1'b0;
            missed_ack   <= 1'b0;
            cnt          <= 16'd0;
            half_phase   <= 1'b0;
            rdata_valid  <= 1'b0;
        end else begin
            rdata_valid <= 1'b0;
            missed_ack  <= 1'b0;
            case (state)
                S_IDLE: begin
                    busy <= 1'b0;
                    cmd_ready <= 1'b1;
                    sda_oe <= 1'b0;
                    scl_oe <= 1'b0;
                    cnt <= 16'd0;
                    half_phase <= 1'b0;
                    if (cmd_valid) begin
                        addr      <= cmd_addr;
                        tx_data   <= cmd_wdata;
                        bit_pos   <= 3'd6;  // 7 bits for address
                        rx_data   <= 8'd0;
                        cmd_ready <= 1'b0;
                        busy      <= 1'b1;
                        state     <= S_START;
                    end
                end
                S_START: begin
                    // START condition: SDA falls while SCL high
                    sda_oe   <= 1'b1;
                    scl_oe   <= 1'b0;
                    cnt      <= 16'd0;
                    half_phase <= 1'b0;
                    state    <= S_ADDR;
                end
                S_ADDR: begin
                    if (cnt < prescale) begin
                        cnt <= cnt + 1;
                    end else begin
                        cnt <= 16'd0;
                        half_phase <= ~half_phase;
                        if (!half_phase) begin
                            sda_oe <= addr[bit_pos];
                            if (bit_pos > 3'd0)
                                bit_pos <= bit_pos - 1'b1;
                            else
                                state <= S_ADDR_ACK;
                        end
                    end
                end
                S_ADDR_ACK: begin
                    if (cnt < prescale) begin
                        cnt <= cnt + 1;
                    end else begin
                        cnt <= 16'd0;
                        half_phase <= ~half_phase;
                        if (half_phase && sda_i) begin
                            missed_ack <= 1'b1;
                            state <= S_END;
                        end else if (!half_phase) begin
                            // ACK received, proceed to data
                            if (cmd_read) begin
                                bit_pos <= 3'd7;
                                state <= S_DATA;
                            end else begin
                                bit_pos <= 3'd7;
                                tx_data <= cmd_wdata;
                                state <= S_DATA;
                            end
                        end
                    end
                end
                S_DATA: begin
                    if (cnt < prescale) begin
                        cnt <= cnt + 1;
                    end else begin
                        cnt <= 16'd0;
                        half_phase <= ~half_phase;
                        if (!half_phase) begin
                            if (cmd_read) begin
                                rx_data <= {rx_data[6:0], sda_i};
                            end else begin
                                sda_oe <= tx_data[bit_pos];
                            end
                            if (bit_pos > 3'd0)
                                bit_pos <= bit_pos - 1'b1;
                            else
                                state <= S_END;
                        end
                    end
                end
                S_END: begin
                    // STOP condition: SDA rises while SCL high
                    sda_oe   <= 1'b1;
                    scl_oe   <= 1'b0;
                    cmd_ready<= 1'b1;
                    busy     <= 1'b0;
                    if (cmd_read)
                        cmd_rdata <= rx_data;
                    rdata_valid <= 1'b1;
                    state     <= S_IDLE;
                end
                default: state <= S_IDLE;
            endcase
        end
    end

endmodule
