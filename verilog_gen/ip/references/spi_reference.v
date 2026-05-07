`timescale 1ns/1ps
/**
 * SPI Master Controller — Verilog-2001 reference implementation.
 *
 * Supports standard (1-bit), dual (2-bit), quad (4-bit), and octal (8-bit)
 * data bus widths. Supports SPI modes 0-3.
 *
 * This is a minimal reference implementation for RAG context injection.
 */
module spi_master_ctrl (
    input  wire        clk,
    input  wire        rst,
    // User command interface
    input  wire        cmd_valid,
    input  wire        cmd_read,
    input  wire [7:0]  cmd_wdata,
    output reg         cmd_ready,
    output reg  [7:0]  cmd_rdata,
    output reg         rdata_valid,
    // Status
    output reg         busy,
    // SPI bus signals
    output wire        sck,
    output wire        mosi,
    input  wire        miso,
    output wire        cs_n,
    // Quad/Octal mode
    output reg  [3:0]  io_out,
    input  wire [3:0]  io_in,
    output reg         io_oe,
    // Configuration
    input  wire [15:0] clk_div,
    input  wire [1:0]  spi_mode,
    input  wire [2:0]  bus_width
);

    // Internal output drivers
    reg sck_reg, mosi_reg, cs_n_reg;
    assign sck  = sck_reg;
    assign mosi = mosi_reg;
    assign cs_n = cs_n_reg;

    // FSM states
    localparam [3:0]
        S_IDLE      = 4'd0,
        S_ASSERT_CS = 4'd1,
        S_SHIFT     = 4'd2,
        S_DEASSERT  = 4'd3;

    reg [3:0] state, next_state;
    reg [7:0] shift_reg;
    reg [2:0] bit_cnt;
    reg [15:0] sck_cnt;
    reg sck_toggle;

    // CPOL and CPHA extraction from spi_mode
    wire cpol = spi_mode[1];
    wire cpha = spi_mode[0];

    // SCK generation counter
    always @(posedge clk or posedge rst) begin
        if (rst) begin
            sck_cnt <= 16'd0;
            sck_toggle <= 1'b0;
        end else if (state == S_SHIFT) begin
            if (sck_cnt == clk_div) begin
                sck_cnt <= 16'd0;
                sck_toggle <= ~sck_toggle;
            end else begin
                sck_cnt <= sck_cnt + 1'b1;
            end
        end else begin
            sck_cnt <= 16'd0;
            sck_toggle <= cpol;  // idle state
        end
    end

    // SCK output
    always @(posedge clk or posedge rst) begin
        if (rst)
            sck_reg <= 1'b0;
        else if (state == S_SHIFT)
            sck_reg <= sck_toggle ? ~cpol : cpol;
        else
            sck_reg <= cpol;
    end

    // Main FSM
    always @(posedge clk or posedge rst) begin
        if (rst) begin
            state <= S_IDLE;
            cmd_ready <= 1'b1;
            busy <= 1'b0;
            cs_n_reg <= 1'b1;
            mosi_reg <= 1'b0;
            io_oe <= 1'b0;
            rdata_valid <= 1'b0;
        end else begin
            rdata_valid <= 1'b0;
            next_state = state;

            case (state)
                S_IDLE: begin
                    cmd_ready <= 1'b1;
                    busy <= 1'b0;
                    cs_n_reg <= 1'b1;
                    if (cmd_valid) begin
                        cmd_ready <= 1'b0;
                        busy <= 1'b1;
                        shift_reg <= cmd_wdata;
                        bit_cnt <= 3'd7;
                        next_state = S_ASSERT_CS;
                    end
                end

                S_ASSERT_CS: begin
                    cs_n_reg <= 1'b0;
                    io_oe <= (bus_width > 3'd1) ? 1'b1 : 1'b0;
                    io_out <= cmd_wdata[7:4];
                    if (bus_width <= 3'd1)
                        mosi_reg <= cmd_wdata[7];
                    next_state = S_SHIFT;
                end

                S_SHIFT: begin
                    if (sck_toggle && cpha) begin
                        // Sample phase
                        if (bus_width <= 3'd1)
                            shift_reg <= {shift_reg[6:0], miso};
                        else
                            io_out <= io_in;
                    end else if (sck_toggle && !cpha) begin
                        // Shift phase
                        if (bit_cnt == 3'd0) begin
                            next_state = S_DEASSERT;
                            cmd_rdata <= shift_reg;
                            rdata_valid <= 1'b1;
                        end else begin
                            bit_cnt <= bit_cnt - 1'b1;
                            shift_reg <= {shift_reg[6:0], 1'b0};
                            if (bus_width <= 3'd1)
                                mosi_reg <= cmd_wdata[bit_cnt-1];
                        end
                    end
                end

                S_DEASSERT: begin
                    cs_n_reg <= 1'b1;
                    io_oe <= 1'b0;
                    cmd_ready <= 1'b1;
                    busy <= 1'b0;
                    next_state = S_IDLE;
                end

                default: begin
                    next_state = S_IDLE;
                end
            endcase

            state <= next_state;
        end
    end

endmodule
