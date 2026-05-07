`timescale 1ns/1ps
/**
 * Counter testbench — known-good reference for 4-bit up counter.
 * Tests: reset behavior, counting with enable, overflow detection.
 */
module tb;

    reg clk = 0;
    always #5 clk = ~clk;

    reg rst_n;
    reg enable;
    wire [3:0] count;
    wire overflow;
    integer fail_count = 0;
    integer i;

    up_counter_4bit dut (
        .clk(clk),
        .rst_n(rst_n),
        .enable(enable),
        .count(count),
        .overflow(overflow)
    );

    initial begin
        $dumpfile("tb_counter.vcd");
        $dumpvars(0, tb);
        fail_count = 0;

        // Test reset
        rst_n = 0;
        enable = 0;
        @(posedge clk); #1;
        @(posedge clk); #1;
        rst_n = 1;
        @(posedge clk); #1;

        // After reset, count should be 0
        if (count !== 4'd0) begin
            $display("FAIL: count should be 0 after reset, got %0d", count);
            fail_count = fail_count + 1;
        end

        // Test enable=0 (counter should not increment)
        enable = 0;
        repeat(5) @(posedge clk); #1;
        if (count !== 4'd0) begin
            $display("FAIL: count should stay 0 when enable=0");
            fail_count = fail_count + 1;
        end

        // Test counting with enable=1
        enable = 1;
        for (i = 1; i <= 16; i = i + 1) begin
            @(posedge clk); #1;
            if (count !== i[3:0]) begin
                $display("FAIL: count=%0d expected=%0d at cycle %0d", count, i[3:0], i);
                fail_count = fail_count + 1;
            end
            // Overflow should be 1 only when wrapping 15→0 (cycle 16)
            if (i == 16 && overflow !== 1'b1) begin
                $display("FAIL: overflow should be 1 at wrap");
                fail_count = fail_count + 1;
            end
        end

        // After wrap, count should be 0
        if (count !== 4'd0) begin
            $display("FAIL: count should be 0 after wrap");
            fail_count = fail_count + 1;
        end

        // Overflow should clear next cycle
        @(posedge clk); #1;
        if (overflow !== 1'b0) begin
            $display("FAIL: overflow should be 0 after wrap cycle");
            fail_count = fail_count + 1;
        end

        if (fail_count == 0)
            $display("PASS: all counter tests passed");
        else
            $display("FAIL: %0d counter test(s) failed", fail_count);
        $finish;
    end

endmodule
