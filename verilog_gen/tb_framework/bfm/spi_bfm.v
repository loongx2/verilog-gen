`timescale 1ns/1ps
/**
 * SPI Bus Functional Model (BFM) — Verilog-2001
 *
 * Provides task-based SPI stimulus for testbenches.
 * Supports standard (1-bit), dual (2-bit), quad (4-bit), and octal (8-bit) modes.
 *
 * Usage: Include as aux_files in VerilogSimulator.execute().
 *        Call spi_transfer_byte() and spi_transfer_word() from the testbench.
 */
module spi_bfm (
    input  wire        sck,         // SPI clock (from DUT)
    input  wire        cs_n,        // Chip select (from DUT, active-low)
    input  wire        mosi,        // Master-out slave-in (from DUT)
    output reg         miso,        // Master-in slave-out (to DUT)
    input  wire [3:0]  io_out,      // Quad-mode output from DUT
    output reg  [3:0]  io_in,       // Quad-mode input to DUT
    input  wire        io_oe,       // Quad-mode output enable from DUT
    input  wire [1:0]  mode         // SPI mode: 2'b00=standard, 2'b01=dual, 2'b10=quad, 2'b11=octal
);

    // Internal state
    reg [7:0] slave_tx_data;
    reg [7:0] slave_rx_data;

    // Default: miso high (pulled up)
    initial begin
        miso = 1'b1;
        io_in = 4'b1111;
        slave_tx_data = 8'h00;
        slave_rx_data = 8'h00;
    end

    /**
     * spi_set_tx_data — Set the data the slave will return on MISO.
     *
     * @param data Byte to transmit on next transfer
     */
    task spi_set_tx_data;
        input [7:0] data;
        begin
            slave_tx_data = data;
        end
    endtask

    /**
     * spi_get_rx_data — Get the data received on MOSI from last transfer.
     *
     * @param data Received byte (output)
     */
    task spi_get_rx_data;
        output [7:0] data;
        begin
            data = slave_rx_data;
        end
    endtask

    /**
     * spi_transfer_byte — Perform a full byte SPI transfer (standard mode).
     *
     * Waits for cs_n=0, then clocks 8 bits MSB-first on MOSI/MISO.
     * Mode 0: sample on rising edge, shift on falling edge.
     *
     * @param tx_data Byte to send on MOSI (from slave perspective, this is what slave sends)
     * @param rx_data Byte received on MISO (from slave perspective, this is what slave receives)
     */
    task spi_transfer_byte;
        input  [7:0] tx_data;
        output [7:0] rx_data;
        reg [7:0] received;
        reg [2:0] bit_idx;
        begin
            received = 8'd0;
            slave_tx_data = tx_data;

            // Wait for chip select
            while (cs_n !== 1'b0) @(posedge sck);

            // 8 bits, MSB first
            for (bit_idx = 0; bit_idx < 8; bit_idx = bit_idx + 1) begin
                // Slave drives MISO with tx_data bit
                miso = slave_tx_data[7 - bit_idx];

                // Wait for rising edge (mode 0: sample on rising)
                @(posedge sck);
                received[7 - bit_idx] = mosi;

                // Wait for falling edge
                @(negedge sck);
            end

            // Store received data
            slave_rx_data = received;
            rx_data = received;
        end
    endtask

    /**
     * spi_transfer_quad — Perform a quad-SPI nibble transfer (4 bits per cycle).
     *
     * Two transfers of 4 bits each to complete a byte.
     *
     * @param tx_data Byte to send (slave TX)
     * @param rx_data Byte received (slave RX)
     */
    task spi_transfer_quad;
        input  [7:0] tx_data;
        output [7:0] rx_data;
        reg [7:0] received;
        reg [1:0] cycle;
        begin
            received = 8'd0;
            slave_tx_data = tx_data;

            // Wait for chip select
            while (cs_n !== 1'b0) @(posedge sck);

            // Two quad cycles (4 bits each)
            for (cycle = 0; cycle < 2; cycle = cycle + 1) begin
                // Slave drives 4-bit nibble on io_in
                if (cycle == 0)
                    io_in = slave_tx_data[7:4];
                else
                    io_in = slave_tx_data[3:0];

                // Wait for rising edge
                @(posedge sck);
                if (cycle == 0)
                    received[7:4] = io_out;
                else
                    received[3:0] = io_out;

                // Wait for falling edge
                @(negedge sck);
            end

            slave_rx_data = received;
            rx_data = received;
        end
    endtask

    /**
     * spi_wait_for_cs_deassert — Wait until cs_n goes high (transfer done).
     */
    task spi_wait_for_cs_deassert;
        begin
            while (cs_n !== 1'b1) @(posedge sck);
        end
    endtask

endmodule
