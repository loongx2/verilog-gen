`timescale 1ns/1ps
/**
 * SMBus testbench — basic transaction verification.
 */
module tb;

    reg clk = 0;
    always #5 clk = ~clk;

    reg rst_n;
    reg cmd_valid;
    reg cmd_read;
    reg [6:0] cmd_addr;
    reg [7:0] cmd_wdata;
    wire cmd_ready;
    wire [7:0] cmd_rdata;
    wire rdata_valid;
    wire busy;
    wire missed_ack;
    wire timeout_error;
    wire pec_error;
    wire alert_received;
    wire scl_i, scl_o, sda_i, sda_o;
    reg [15:0] prescale;
    reg [31:0] timeout_cycles;

    reg slave_sda;
    assign sda_i = slave_sda;
    assign scl_i = scl_o;

    smbus_master_ctrl dut (
        .clk(clk),
        .rst_n(rst_n),
        .cmd_valid(cmd_valid),
        .cmd_read(cmd_read),
        .cmd_addr(cmd_addr),
        .cmd_wdata(cmd_wdata),
        .cmd_ready(cmd_ready),
        .cmd_rdata(cmd_rdata),
        .rdata_valid(rdata_valid),
        .busy(busy),
        .missed_ack(missed_ack),
        .timeout_error(timeout_error),
        .pec_error(pec_error),
        .alert_received(alert_received),
        .scl_i(scl_i),
        .scl_o(scl_o),
        .sda_i(sda_i),
        .sda_o(sda_o),
        .prescale(prescale),
        .timeout_cycles(timeout_cycles)
    );

    always @(posedge clk) begin
        if (!rst_n)
            slave_sda <= 1'b1;
        else if (busy && sda_o === 1'bz)
            slave_sda <= 1'b0;
        else
            slave_sda <= 1'b1;
    end

    integer fail_count = 0;

    initial begin
        $dumpfile("tb_smbus.vcd");
        $dumpvars(0, tb);

        prescale = 16'd10;
        timeout_cycles = 32'd100000;
        fail_count = 0;

        rst_n = 1'b0;
        cmd_valid = 1'b0;
        repeat(5) @(posedge clk);
        rst_n = 1'b1;
        @(posedge clk); #1;

        // Test: Write transaction
        cmd_valid = 1;
        cmd_read = 0;
        cmd_addr = 7'h50;
        cmd_wdata = 8'h55;
        @(posedge clk); #1;
        cmd_valid = 0;

        while (!cmd_ready) @(posedge clk); #1;

        if (missed_ack) begin
            $display("FAIL: unexpected NACK");
            fail_count = fail_count + 1;
        end else if (timeout_error) begin
            $display("FAIL: unexpected timeout");
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: SMBus write completed");
        end

        // Test: Read transaction
        @(posedge clk); #1;
        cmd_valid = 1;
        cmd_read = 1;
        cmd_addr = 7'h50;
        @(posedge clk); #1;
        cmd_valid = 0;

        while (!cmd_ready) @(posedge clk); #1;

        if (!missed_ack && !timeout_error)
            $display("PASS: SMBus read completed");
        else begin
            $display("FAIL: SMBus read failed");
            fail_count = fail_count + 1;
        end

        if (fail_count == 0)
            $display("PASS: all SMBus tests passed");
        else
            $display("FAIL: %0d SMBus test(s) failed", fail_count);
        $finish;
    end

endmodule
