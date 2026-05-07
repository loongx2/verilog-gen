`timescale 1ns/1ps
/**
 * I2C master NACK testbench — verifies missed_ack detection.
 *
 * The slave model deliberately does NOT pull SDA low during the ACK bit
 * of the address phase, simulating a missing/unresponsive slave.
 * The DUT should detect SDA high during the ACK cycle and assert missed_ack.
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

    // Simple slave model: configurable ACK/NACK
    reg [2:0] bit_cnt;
    reg [1:0] slave_state;
    reg force_nack;  // Set to 1 to force NACK on next transaction
    reg scl_tick;

    initial begin
        $dumpfile("tb_nack_dump.vcd");
        $dumpvars(0, tb);

        slave_sda_drive = 1'b1;  // Default: slave releases bus
        bit_cnt = 3'd0;
        slave_state = 2'd0;  // IDLE
        force_nack = 1'b0;
        scl_tick = 1'b0;
    end

    // Simple slave model: ACK or NACK based on force_nack flag
    always @(posedge clk) begin
        if (!rst_n) begin
            slave_sda_drive <= 1'b1;
            bit_cnt <= 3'd0;
            slave_state <= 2'd0;
        end else begin
            case (slave_state)
                2'd0: begin
                    // IDLE
                    if (sda === 1'b0 && busy === 1'b1) begin
                        // Transaction started
                        slave_state <= 2'd1;
                        bit_cnt <= 3'd7;
                        scl_tick <= 1'b0;
                    end
                end
                2'd1: begin
                    // ACK byte: pull SDA low during ACK bit (unless force_nack)
                    if (scl === 1'b1 && scl_tick === 1'b0) begin
                        scl_tick <= 1'b1;
                        if (bit_cnt == 3'd0) begin
                            // ACK phase — check if we should NACK
                            if (force_nack) begin
                                slave_sda_drive <= 1'b1;  // NACK — release SDA
                                force_nack <= 1'b0;       // Reset flag
                            end else begin
                                slave_sda_drive <= 1'b0;  // ACK — pull SDA low
                            end
                        end
                    end else if (scl === 1'b0) begin
                        scl_tick <= 1'b0;
                        if (bit_cnt > 3'd0) begin
                            bit_cnt <= bit_cnt - 1;
                            // During data bits, always release SDA (let master drive)
                            slave_sda_drive <= 1'b1;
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
    reg missed_ack_seen;

    initial begin
        fail_count = 0;
        missed_ack_seen = 1'b0;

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

        // Test: NACK detection during address phase
        force_nack = 1'b1;  // Force NACK on next transaction
        cmd_valid = 1;
        cmd_read = 0;
        cmd_addr = 7'h50;
        @(posedge clk); #1;
        cmd_valid = 0;

        // Wait for missed_ack or cmd_ready (with timeout)
        timeout = 0;
        while (!missed_ack && !cmd_ready && timeout < 100000) begin
            @(posedge clk); #1;
            timeout = timeout + 1;
        end

        // Check if missed_ack was asserted
        if (missed_ack) missed_ack_seen = 1'b1;

        // Wait for cmd_ready (transaction complete)
        timeout = 0;
        while (!cmd_ready && timeout < 100000) begin
            @(posedge clk); #1;
            timeout = timeout + 1;
        end

        // Verify NACK was detected
        if (!missed_ack_seen) begin
            $display("FAIL: missed_ack was not asserted during NACK");
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: NACK correctly detected (missed_ack asserted)");
        end

        // Verify transaction terminates (cmd_ready returns)
        if (cmd_ready !== 1'b1) begin
            $display("FAIL: cmd_ready did not return after NACK");
            fail_count = fail_count + 1;
        end else begin
            $display("PASS: cmd_ready returned after NACK");
        end

        // Final check
        if (fail_count == 0)
            $display("PASS: all NACK tests passed");
        else
            $display("FAIL: %0d NACK test(s) failed", fail_count);

        $finish;
    end

endmodule
