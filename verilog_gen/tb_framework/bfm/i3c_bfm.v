`timescale 1ns/1ps
/**
 * I3C Bus Functional Model (BFM) — Verilog-2001
 *
 * Provides task-based I3C stimulus for testbenches.
 * Models I3C open-drain and push-pull bus behavior.
 *
 * Usage: Include as aux_files in VerilogSimulator.execute().
 */
module i3c_bfm (
    input  wire scl,          // I3C clock (from DUT)
    input  wire sda_out,      // I3C SDA output from DUT
    input  wire sda_oe,       // SDA output enable (1=DUT drives)
    output reg sda_in,        // SDA input to DUT (from slave)
    output reg scl_in,        // SCL input to DUT (for clock stretching)
    input  wire push_pull     // Push-pull mode flag from DUT
);

    // Internal state
    reg [7:0] slave_tx_data;
    reg [7:0] slave_rx_data;
    reg slave_sda_drv;
    reg slave_sda_val;
    reg ibi_pending;

    initial begin
        slave_tx_data = 8'h00;
        slave_rx_data = 8'h00;
        slave_sda_drv = 1'b0;
        slave_sda_val = 1'b1;
        ibi_pending = 1'b0;
        sda_in = 1'b1;  // Pull-up
    end

    /**
     * i3c_set_tx_data — Set data for slave to transmit.
     */
    task i3c_set_tx_data;
        input [7:0] data;
        begin
            slave_tx_data = data;
        end
    endtask

    /**
     * i3c_get_rx_data — Get data received from master.
     */
    task i3c_get_rx_data;
        output [7:0] data;
        begin
            data = slave_rx_data;
        end
    endtask

    /**
     * i3c_start — Generate START condition (SDA falls while SCL high).
     */
    task i3c_start;
        begin
            sda_in = 1'b1;
            scl_in = 1'b1;
            #1;
            sda_in = 1'b0;  // SDA falls while SCL high
            #1;
            scl_in = 1'b0;  // Then SCL falls
        end
    endtask

    /**
     * i3c_stop — Generate STOP condition (SDA rises while SCL high).
     */
    task i3c_stop;
        begin
            scl_in = 1'b0;
            sda_in = 1'b0;
            #1;
            scl_in = 1'b1;  // SCL rises first
            #1;
            sda_in = 1'b1;  // Then SDA rises (STOP)
        end
    endtask

    /**
     * i3c_write_byte — Send a byte from slave to master (for read transactions).
     *
     * @param data Byte to send
     * @param ack  1 if master ACKed, 0 if NACK
     */
    task i3c_write_byte;
        input [7:0] data;
        output ack;
        reg [2:0] bit_idx;
        begin
            for (bit_idx = 0; bit_idx < 8; bit_idx = bit_idx + 1) begin
                // Slave drives SDA with data bit (MSB first)
                slave_sda_drv = 1'b1;
                slave_sda_val = data[7 - bit_idx];
                sda_in = slave_sda_val;

                // Wait for SCL high (sample edge)
                while (scl !== 1'b1) #1;
                #1;
                while (scl !== 1'b0) #1;
            end

            // ACK bit: slave releases SDA, master should pull low
            slave_sda_drv = 1'b0;
            sda_in = 1'b1;  // Release
            while (scl !== 1'b1) #1;
            ack = (sda_out === 1'b0);  // Master ACKs by pulling SDA low
            while (scl !== 1'b0) #1;
        end
    endtask

    /**
     * i3c_read_byte — Receive a byte from master (for write transactions).
     *
     * @param data Received byte
     * @param send_nak 1 to NACK after receiving
     */
    task i3c_read_byte;
        output [7:0] data;
        input send_nak;
        reg [7:0] received;
        reg [2:0] bit_idx;
        begin
            received = 8'd0;
            for (bit_idx = 0; bit_idx < 8; bit_idx = bit_idx + 1) begin
                // Sample SDA on SCL high
                while (scl !== 1'b1) #1;
                received[7 - bit_idx] = sda_out;
                while (scl !== 1'b0) #1;
            end

            // ACK/NACK: slave pulls SDA low to ACK
            if (!send_nak) begin
                sda_in = 1'b0;  // ACK
            end else begin
                sda_in = 1'b1;  // NACK
            end
            while (scl !== 1'b1) #1;
            #1;
            while (scl !== 1'b0) #1;
            sda_in = 1'b1;  // Release

            data = received;
            slave_rx_data = received;
        end
    endtask

    /**
     * i3c_request_ibi — Slave requests an in-band interrupt.
     * Pulls SDA low while SCL is high (like START but during idle).
     */
    task i3c_request_ibi;
        begin
            ibi_pending = 1'b1;
            sda_in = 1'b0;  // Pull SDA low while SCL high
            #1;
            // Wait for master to acknowledge IBI
            while (scl !== 1'b1) #1;
            #1;
            while (scl !== 1'b0) #1;
            ibi_pending = 1'b0;
            sda_in = 1'b1;
        end
    endtask

endmodule
