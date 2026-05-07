`timescale 1ns/1ps
/**
 * UART controller — working reference implementation.
 * AXI-Stream interface with configurable baud rate.
 * Loopback-capable: TX → RX for self-testing.
 */
module uart_ctrl (
    input  wire        clk,
    input  wire        rst,
    // AXI-Stream TX input
    input  wire [7:0]  s_axis_tdata,
    input  wire        s_axis_tvalid,
    output wire        s_axis_tready,
    // AXI-Stream RX output
    output wire [7:0]  m_axis_tdata,
    output wire        m_axis_tvalid,
    input  wire        m_axis_tready,
    // UART physical pins
    input  wire        rxd,
    output wire        txd,
    // Status
    output wire        tx_busy,
    output wire        rx_busy,
    output wire        rx_overrun_error,
    output wire        rx_frame_error,
    // Configuration
    input  wire [15:0] prescale
);

    // Baud generator
    reg [15:0] baud_cnt;
    reg        baud_tick;

    always @(posedge clk or posedge rst) begin
        if (rst) begin
            baud_cnt  <= 16'd0;
            baud_tick <= 1'b0;
        end else if (baud_cnt == prescale) begin
            baud_cnt  <= 16'd1;
            baud_tick <= 1'b1;
        end else begin
            baud_cnt  <= baud_cnt + 1'b1;
            baud_tick <= 1'b0;
        end
    end

    // TX state
    reg        txd_reg;
    reg [7:0]  tx_data;
    reg [3:0]  tx_bit_cnt;
    reg        tx_started;
    reg        tx_done;
    reg [1:0]  tx_state;

    localparam TX_IDLE=0, TX_START=1, TX_DATA=2, TX_STOP=3;

    assign txd = txd_reg;
    assign s_axis_tready = !tx_started;
    assign tx_busy = tx_started;

    // TX: single-process FSM
    always @(posedge clk or posedge rst) begin
        if (rst) begin
            txd_reg    <= 1'b1;
            tx_started <= 1'b0;
            tx_done    <= 1'b0;
            tx_state   <= TX_IDLE;
        end else begin
            tx_done <= 1'b0;
            case (tx_state)
                TX_IDLE: begin
                    txd_reg <= 1'b1;
                    if (s_axis_tvalid && !tx_started) begin
                        tx_data    <= s_axis_tdata;
                        tx_started <= 1'b1;
                        tx_bit_cnt <= 4'd0;
                        tx_state   <= TX_START;
                    end
                end
                TX_START: begin
                    txd_reg <= 1'b0;  // Start bit
                    if (baud_tick)
                        tx_state <= TX_DATA;
                end
                TX_DATA: begin
                    txd_reg <= tx_data[tx_bit_cnt];
                    if (baud_tick && tx_bit_cnt == 4'd7)
                        tx_state <= TX_STOP;
                    else if (baud_tick)
                        tx_bit_cnt <= tx_bit_cnt + 1'b1;
                end
                TX_STOP: begin
                    txd_reg <= 1'b1;  // Stop bit
                    if (baud_tick) begin
                        tx_state   <= TX_IDLE;
                        tx_started <= 1'b0;
                        tx_done    <= 1'b1;
                    end
                end
                default: tx_state <= TX_IDLE;
            endcase
        end
    end

    // RX state
    reg [7:0]  rx_data;
    reg [3:0]  rx_bit_cnt;
    reg        rx_started;
    reg [1:0]  rx_state;
    reg [7:0]  m_axis_tdata_reg;
    reg        m_axis_tvalid_reg;
    reg        rx_overrun_error_reg;
    reg        rx_frame_error_reg;

    localparam RX_IDLE=0, RX_START=1, RX_DATA=2, RX_STOP=3;

    assign m_axis_tdata = m_axis_tdata_reg;
    assign m_axis_tvalid = m_axis_tvalid_reg;
    assign rx_busy = rx_started;
    assign rx_overrun_error = rx_overrun_error_reg;
    assign rx_frame_error = rx_frame_error_reg;

    // RX: single-process FSM
    always @(posedge clk or posedge rst) begin
        if (rst) begin
            rx_started           <= 1'b0;
            rx_state             <= RX_IDLE;
            m_axis_tvalid_reg    <= 1'b0;
            rx_overrun_error_reg <= 1'b0;
            rx_frame_error_reg   <= 1'b0;
        end else begin
            m_axis_tvalid_reg    <= 1'b0;  // pulse
            rx_overrun_error_reg <= 1'b0;
            rx_frame_error_reg   <= 1'b0;

            case (rx_state)
                RX_IDLE: begin
                    rx_started <= 1'b0;
                    if (rxd === 1'b0) begin
                        rx_started <= 1'b1;
                        rx_bit_cnt <= 4'd0;
                        rx_state   <= RX_START;
                    end
                end
                RX_START: begin
                    if (baud_tick) begin
                        // Wait 1 baud period to reach center of first data bit
                        rx_state   <= RX_DATA;
                        rx_bit_cnt <= 4'd0;
                    end
                end
                RX_DATA: begin
                    if (baud_tick) begin
                        rx_data[rx_bit_cnt] <= rxd;
                        if (rx_bit_cnt == 4'd7)
                            rx_state <= RX_STOP;
                        else
                            rx_bit_cnt <= rx_bit_cnt + 1'b1;
                    end
                end
                RX_STOP: begin
                    if (baud_tick) begin
                        if (rxd !== 1'b1) begin
                            rx_frame_error_reg <= 1'b1;
                        end else if (m_axis_tvalid_reg) begin
                            // Previous data not consumed
                            rx_overrun_error_reg <= 1'b1;
                        end else begin
                            m_axis_tdata_reg <= rx_data;
                            m_axis_tvalid_reg <= 1'b1;
                        end
                        rx_state   <= RX_IDLE;
                        rx_started <= 1'b0;
                    end
                end
                default: rx_state <= RX_IDLE;
            endcase
        end
    end

endmodule
