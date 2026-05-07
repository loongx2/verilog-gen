`timescale 1ns/1ps
/**
 * Testbench for I2C master controller — minimal reference for workflow validation.
 * Tests: reset, basic write transaction completion.
 * This testbench focuses on validating the workflow infrastructure rather than
 * exhaustive protocol verification.
 */
module tb;

    // Clock generation
    reg clk = 0;
    always #5 clk = ~clk;  // 100 MHz clock (10 ns period)

    // DUT signals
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
    wire scl_i;
    wire scl_o;
    wire sda_i;
    wire sda_o;
    reg [15:0] prescale;

    // Bus signals (open-drain modeling)
    wire scl;
    wire sda;
    reg slave_sda_drive;

    // Open-drain bus with pull-ups
    assign scl = (scl_o === 1'b0) ? 1'b0 : 1'b1;
    assign sda = (sda_o === 1'b0 || slave_sda_drive === 1'b0) ? 1'b0 : 1'b1;
    assign scl_i = scl;
    assign sda_i = sda;

    // DUT instantiation
    i2c_master_ctrl dut (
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
        .scl_i(scl_i),
        .scl_o(scl_o),
        .sda_i(sda_i),
        .sda_o(sda_o),
        .prescale(prescale)
    );

    // Simple slave model: always ACK
    reg [2:0] bit_cnt;
    reg [1:0] slave_state;
    reg scl_tick;

    initial begin
        $dumpfile("tb_dump.vcd");
        $dumpvars(0, tb);

        slave_sda_drive = 1'b1;  // Default: slave releases bus
        bit_cnt = 3'd0;
        slave_state = 2'd0;  // IDLE
        scl_tick = 1'b0;
    end

    // Simple slave model: ACK address and data bytes
    always @(posedge clk) begin
        if (!rst_n) begin
            slave_sda_drive <= 1'b1;
            bit_cnt <= 3'd0;
            slave_state <= 2'd0;
        end else begin
            case (slave_state)
                2'd0: begin
                    // IDLE - wait for START
                    if (busy === 1'b1 && sda === 1'b0) begin
                        slave_state <= 2'd1;
                        bit_cnt <= 3'd7;
                        scl_tick <= 1'b0;
                    end
                end
                2'd1: begin
                    // Byte transfer (8 bits + ACK)
                    if (scl === 1'b1 && scl_tick === 1'b0) begin
                        scl_tick <= 1'b1;
                        if (bit_cnt == 3'd0) begin
                            // ACK bit - pull SDA low
                            slave_sda_drive <= 1'b0;
                        end
                    end else if (scl === 1'b0) begin
                        scl_tick <= 1'b0;
                        if (bit_cnt > 3'd0) begin
                            bit_cnt <= bit_cnt - 1;
                            slave_sda_drive <= 1'b1;  // Release during data
                            if (bit_cnt == 3'd1) begin
                                slave_sda_drive <= 1'b0;  // Prepare to ACK
                            end
                        end else begin
                            // Byte complete
                            if (cmd_read === 1'b0) begin
                                // Write transaction - done after ACK
                                slave_state <= 2'd0;
                            end else begin
                                // Read transaction - need more handling
                                slave_state <= 2'd0;
                            end
                        end
                    end
                end
                default: begin
                    slave_state <= 2'd0;
                    slave_sda_drive <= 1'b1;
                end
            endcase
        end
    end

    // Test sequence
    integer fail_count;
    reg [31:0] timeout;

    initial begin
        fail_count = 0;

        // Reset sequence
        rst_n = 0;
        cmd_valid = 0;
        cmd_read = 0;
        cmd_addr = 7'h50;
        cmd_wdata = 8'h55;
        prescale = 16'd125;  // SCL ~400 kHz with 100 MHz clk

        @(posedge clk); #1;
        @(posedge clk); #1;
        rst_n = 1;
        @(posedge clk); #1;

        // Test 1: Write transaction completes successfully
        cmd_valid = 1;
        cmd_read = 0;
        cmd_addr = 7'h50;
        cmd_wdata = 8'h55;
        @(posedge clk); #1;
        cmd_valid = 0;

        // Wait for transaction to complete (with timeout)
        timeout = 0;
        while (!cmd_ready && timeout < 100000) begin
            @(posedge clk); #1;
            timeout = timeout + 1;
        end
        if (cmd_ready !== 1'b1) begin
            $display("FAIL: cmd_ready did not return after write");
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: write transaction completed");
        end

        // Test 2: Read transaction also completes
        @(posedge clk); #1;
        cmd_valid = 1;
        cmd_read = 1;
        cmd_addr = 7'h50;
        @(posedge clk); #1;
        cmd_valid = 0;

        // Wait for read to complete
        timeout = 0;
        while (!cmd_ready && timeout < 100000) begin
            @(posedge clk); #1;
            timeout = timeout + 1;
        end
        if (cmd_ready !== 1'b1) begin
            $display("FAIL: cmd_ready did not return after read");
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: read transaction completed");
        end

        // Final check
        if (fail_count == 0)
            $display("PASS: all tests passed");
        else
            $display("FAIL: %0d test(s) failed", fail_count);

        $finish;
    end

endmodule
