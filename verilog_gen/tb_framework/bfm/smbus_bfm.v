`timescale 1ns/1ps
/**
 * SMBus Bus Functional Model (BFM) — Verilog-2001
 *
 * Provides task-based SMBus stimulus for testbenches.
 * Extends I2C BFM with SMBus-specific features: PEC, timeout, ALERT.
 *
 * Usage: Include as aux_files in VerilogSimulator.execute().
 */
module smbus_bfm (
    input  wire scl,           // SMBus clock (from DUT)
    input  wire sda_out,       // SMBus SDA output from DUT
    input  wire sda_oe,        // SDA output enable from DUT
    output reg sda_in,         // SDA input to DUT (from slave)
    input  wire [7:0] pec_calc // PEC value calculated by TB for verification
);

    // Internal state
    reg [7:0] slave_tx_data;
    reg [7:0] slave_rx_data;
    reg [7:0] pec_received;
    reg slave_sda_drv;
    reg slave_sda_val;
    reg alert_pending;
    integer byte_idx;

    // CRC-8 table for SMBus PEC (polynomial x^8 + x^2 + x + 1 = 0x07)
    // Simplified: compute on-the-fly for small data
    function [7:0] crc8;
        input [7:0] data;
        input [7:0] prev_crc;
        reg [7:0] crc;
        reg [7:0] d;
        integer i;
        begin
            crc = prev_crc;
            d = data ^ crc;
            for (i = 0; i < 8; i = i + 1) begin
                if (d[7])
                    crc = (crc << 1) ^ 8'h07;
                else
                    crc = crc << 1;
            end
            crc8 = crc;
        end
    endfunction

    initial begin
        slave_tx_data = 8'h00;
        slave_rx_data = 8'h00;
        pec_received = 8'h00;
        slave_sda_drv = 1'b0;
        slave_sda_val = 1'b1;
        alert_pending = 1'b0;
        sda_in = 1'b1;  // Pull-up
        byte_idx = 0;
    end

    /**
     * smbus_set_tx_data — Set data for slave to transmit.
     */
    task smbus_set_tx_data;
        input [7:0] data;
        begin
            slave_tx_data = data;
        end
    endtask

    /**
     * smbus_get_rx_data — Get data received from master.
     */
    task smbus_get_rx_data;
        output [7:0] data;
        begin
            data = slave_rx_data;
        end
    endtask

    /**
     * smbus_write_byte — Slave sends a byte to master (read transaction).
     *
     * @param data Byte to send
     * @param ack  1 if master ACKed
     */
    task smbus_write_byte;
        input [7:0] data;
        output ack;
        reg [2:0] bit_idx;
        begin
            for (bit_idx = 0; bit_idx < 8; bit_idx = bit_idx + 1) begin
                sda_in = data[7 - bit_idx];
                // Wait for SCL high (sample)
                while (scl !== 1'b1) #1;
                #1;
                while (scl !== 1'b0) #1;
            end

            // ACK bit
            sda_in = 1'b1;  // Release
            while (scl !== 1'b1) #1;
            ack = (sda_out === 1'b0);  // Master ACKs
            while (scl !== 1'b0) #1;
        end
    endtask

    /**
     * smbus_read_byte — Slave receives a byte from master (write transaction).
     *
     * @param data Received byte
     * @param send_nak 1 to NACK after receiving
     */
    task smbus_read_byte;
        output [7:0] data;
        input send_nak;
        reg [7:0] received;
        reg [2:0] bit_idx;
        begin
            received = 8'd0;
            for (bit_idx = 0; bit_idx < 8; bit_idx = bit_idx + 1) begin
                while (scl !== 1'b1) #1;
                received[7 - bit_idx] = sda_out;
                while (scl !== 1'b0) #1;
            end

            // ACK/NACK
            if (!send_nak)
                sda_in = 1'b0;  // ACK
            else
                sda_in = 1'b1;  // NACK
            while (scl !== 1'b1) #1;
            #1;
            while (scl !== 1'b0) #1;
            sda_in = 1'b1;

            data = received;
            slave_rx_data = received;
        end
    endtask

    /**
     * smbus_verify_pec — Verify PEC byte received matches expected.
     *
     * @param pec_byte PEC byte received from master
     * @param expected Expected PEC value
     * @param match 1 if PEC matches
     */
    task smbus_verify_pec;
        input [7:0] pec_byte;
        input [7:0] expected;
        output match;
        begin
            match = (pec_byte === expected);
            pec_received = pec_byte;
        end
    endtask

    /**
     * smbus_send_alert — Slave sends an ALERT response.
     * Pulls SDA low while idle to request master attention.
     */
    task smbus_send_alert;
        begin
            alert_pending = 1'b1;
            sda_in = 1'b0;  // Pull SDA low (ALERT condition)
            // Wait for master to respond
            while (scl !== 1'b1) #1;
            #1;
            while (scl !== 1'b0) #1;
            alert_pending = 1'b0;
            sda_in = 1'b1;
        end
    endtask

    /**
     * smbus_timeout_test — Hold SCL low to trigger master timeout.
     *
     * @param duration_ns How long to hold SCL low (should exceed 35ms)
     */
    task smbus_timeout_test;
        input [31:0] duration_ns;
        begin
            // Simulate slave holding SCL low (clock stretching beyond timeout)
            // In real hardware, this would be the slave device malfunctioning
            #duration_ns;
        end
    endtask

endmodule
