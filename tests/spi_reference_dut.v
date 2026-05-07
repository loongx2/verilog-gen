`timescale 1ns/1ps
/**
 * SPI master controller — simple working reference.
 * Mode 0 (CPOL=0, CPHA=0), MSB-first, 8-bit transfers.
 */
module spi_master_ctrl (
    input  wire        clk,
    input  wire        rst,
    input  wire        cmd_valid,
    input  wire        cmd_read,
    input  wire [7:0]  cmd_wdata,
    output reg         cmd_ready,
    output reg  [7:0]  cmd_rdata,
    output reg         rdata_valid,
    output reg         busy,
    output wire        sck,
    output wire        mosi,
    input  wire        miso,
    output wire        cs_n,
    output reg  [3:0]  io_out,
    input  wire [3:0]  io_in,
    output reg         io_oe,
    input  wire [15:0] clk_div,
    input  wire [1:0]  spi_mode,
    input  wire [2:0]  bus_width
);

    reg sck_reg, mosi_reg, cs_n_reg;
    assign sck  = sck_reg;
    assign mosi = mosi_reg;
    assign cs_n = cs_n_reg;

    // Clock counter
    reg [15:0] cnt;
    reg        half_phase;  // 0=SCK low, 1=SCK high

    // FSM
    localparam [2:0] S_IDLE=0, S_START=1, S_DATA=2, S_END=3;

    reg [2:0] state;
    reg [7:0] tx_data;
    reg [7:0] rx_data;
    reg [2:0] bit_pos;  // 7 down to 0

    always @(posedge clk or posedge rst) begin
        if (rst) begin
            state     <= S_IDLE;
            busy      <= 1'b0;
            cmd_ready <= 1'b1;
            sck_reg   <= 1'b0;
            mosi_reg  <= 1'b0;
            cs_n_reg  <= 1'b1;
            cnt       <= 16'd0;
            half_phase<= 1'b0;
            io_oe     <= 1'b0;
            rdata_valid<= 1'b0;
        end else begin
            rdata_valid <= 1'b0;
            case (state)
                S_IDLE: begin
                    busy <= 1'b0;
                    cmd_ready <= 1'b1;
                    cs_n_reg <= 1'b1;
                    sck_reg <= 1'b0;
                    cnt <= 16'd0;
                    half_phase <= 1'b0;
                    if (cmd_valid) begin
                        tx_data  <= cmd_wdata;
                        bit_pos  <= 3'd7;
                        rx_data  <= 8'd0;
                        cmd_ready<= 1'b0;
                        busy     <= 1'b1;
                        state    <= S_START;
                    end
                end
                S_START: begin
                    cs_n_reg <= 1'b0;  // Assert CS
                    mosi_reg <= tx_data[7];  // First bit
                    state    <= S_DATA;
                end
                S_DATA: begin
                    if (cnt < clk_div) begin
                        cnt <= cnt + 1;
                    end else begin
                        cnt <= 16'd0;
                        half_phase <= ~half_phase;

                        if (!half_phase) begin
                            // SCK just went low (was high) -> sample MISO that was valid during high
                            rx_data <= {rx_data[6:0], miso};
                        end else begin
                            // SCK just went low -> prepare next MOSI
                            if (bit_pos > 3'd0) begin
                                mosi_reg <= tx_data[bit_pos-1];
                                bit_pos  <= bit_pos - 1'b1;
                            end
                        end

                        // Check if transfer complete (after sampling all 8 bits)
                        if (!half_phase && bit_pos == 3'd0) begin
                            state   <= S_END;
                        end
                    end
                end
                S_END: begin
                    cs_n_reg  <= 1'b1;
                    cmd_ready <= 1'b1;
                    busy      <= 1'b0;
                    cmd_rdata <= rx_data;
                    rdata_valid <= 1'b1;
                    state     <= S_IDLE;
                end
                default: state <= S_IDLE;
            endcase
        end
    end

endmodule
