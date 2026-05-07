`timescale 1ns/1ps
/**
 * UART testbench — loopback test (txd → rxd).
 * Tests: TX sends byte, RX receives it, compare data.
 */
module tb;

    reg clk = 0;
    always #5 clk = ~clk;  // 100 MHz

    reg rst;
    reg [7:0] s_axis_tdata;
    reg       s_axis_tvalid;
    wire      s_axis_tready;
    wire [7:0] m_axis_tdata;
    wire      m_axis_tvalid;
    reg       m_axis_tready;
    wire      txd;
    wire      rxd;
    wire      tx_busy, rx_busy;
    wire      rx_overrun_error, rx_frame_error;

    reg [15:0] prescale;
    integer fail_count = 0;

    // Loopback: txd → rxd with 1-cycle delay to avoid race conditions
    reg txd_d;
    always @(posedge clk) txd_d <= txd;
    assign rxd = txd_d;

    uart_ctrl dut (
        .clk(clk),
        .rst(rst),
        .s_axis_tdata(s_axis_tdata),
        .s_axis_tvalid(s_axis_tvalid),
        .s_axis_tready(s_axis_tready),
        .m_axis_tdata(m_axis_tdata),
        .m_axis_tvalid(m_axis_tvalid),
        .m_axis_tready(m_axis_tready),
        .rxd(rxd),
        .txd(txd),
        .tx_busy(tx_busy),
        .rx_busy(rx_busy),
        .rx_overrun_error(rx_overrun_error),
        .rx_frame_error(rx_frame_error),
        .prescale(prescale)
    );

    initial begin
        $dumpfile("tb_uart.vcd");
        $dumpvars(0, tb);

        // Prescale: small value for fast simulation
        // At 100 MHz, prescale=10 → baud = 100M/(10*8) = 1.25 MHz
        prescale = 16'd10;
        fail_count = 0;
        m_axis_tready = 1'b0;

        // Reset
        rst = 1'b1;
        s_axis_tdata = 8'h00;
        s_axis_tvalid = 1'b0;
        repeat(10) @(posedge clk);
        rst = 1'b0;
        @(posedge clk); #1;

        // Test 1: Send 0x55 (01010101)
        s_axis_tdata = 8'h55;
        s_axis_tvalid = 1'b1;
        @(posedge clk); #1;
        while (!s_axis_tready) begin
            @(posedge clk); #1;
        end
        s_axis_tvalid = 1'b0;

        // Wait for RX data
        while (!m_axis_tvalid) begin
            @(posedge clk); #1;
        end
        m_axis_tready = 1'b1;
        @(posedge clk); #1;
        m_axis_tready = 1'b0;

        if (m_axis_tdata !== 8'h55) begin
            $display("FAIL: expected 0x55 got 0x%0h", m_axis_tdata);
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: sent 0x55 received 0x55");
        end

        // Test 2: Send 0xAA (10101010)
        @(posedge clk); #1;
        s_axis_tdata = 8'hAA;
        s_axis_tvalid = 1'b1;
        @(posedge clk); #1;
        while (!s_axis_tready) begin
            @(posedge clk); #1;
        end
        s_axis_tvalid = 1'b0;

        while (!m_axis_tvalid) begin
            @(posedge clk); #1;
        end
        m_axis_tready = 1'b1;
        @(posedge clk); #1;
        m_axis_tready = 1'b0;

        if (m_axis_tdata !== 8'hAA) begin
            $display("FAIL: expected 0xAA got 0x%0h", m_axis_tdata);
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: sent 0xAA received 0xAA");
        end

        // Test 3: Send 0xFF
        @(posedge clk); #1;
        s_axis_tdata = 8'hFF;
        s_axis_tvalid = 1'b1;
        @(posedge clk); #1;
        while (!s_axis_tready) begin
            @(posedge clk); #1;
        end
        s_axis_tvalid = 1'b0;

        while (!m_axis_tvalid) begin
            @(posedge clk); #1;
        end
        m_axis_tready = 1'b1;
        @(posedge clk); #1;
        m_axis_tready = 1'b0;

        if (m_axis_tdata !== 8'hFF) begin
            $display("FAIL: expected 0xFF got 0x%0h", m_axis_tdata);
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: sent 0xFF received 0xFF");
        end

        // Test 4: Send 0x00
        @(posedge clk); #1;
        s_axis_tdata = 8'h00;
        s_axis_tvalid = 1'b1;
        @(posedge clk); #1;
        while (!s_axis_tready) begin
            @(posedge clk); #1;
        end
        s_axis_tvalid = 1'b0;

        while (!m_axis_tvalid) begin
            @(posedge clk); #1;
        end
        m_axis_tready = 1'b1;
        @(posedge clk); #1;
        m_axis_tready = 1'b0;

        if (m_axis_tdata !== 8'h00) begin
            $display("FAIL: expected 0x00 got 0x%0h", m_axis_tdata);
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: sent 0x00 received 0x00");
        end

        if (fail_count == 0)
            $display("PASS: all UART tests passed");
        else
            $display("FAIL: %0d UART test(s) failed", fail_count);
        $finish;
    end

endmodule
