// VerilogMaker Generated Code
// Specification: Create a Quad SPI (QSPI) controller module with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), SPI_CLOCK_DIV (default 4)
- Ports: clk, rst_n (synchronous active-low reset), spi_sck (output), spi_cs_n (output), spi_io (4-bit inout for MOSI/MISO/IO2/IO3), start (input), mode (2-bit input: 00=single, 01=dual, 10=quad), cmd (8-bit input for command byte), addr (24-bit input), tx_data (32-bit input), rx_data (32-bit output), length (5-bit input for data length in bytes), done (output), busy (output)
- Implement SPI modes: single (MOSI/MISO), dual (2-bit IO), quad (4-bit IO)
- Support command phase (8-bit), address phase (24-bit), and data phase (variable length up to 32 bytes)
- Use a state machine (FSM) for protocol sequencing
- Use synchronous active-low reset, non-blocking assignments for sequential logic, and explicit state encoding with localparam
// Timestamp: 2026-04-16T20:59:27.052513
// Success: False
// Model: qwen3.5:9b
//

module qspi_controller (
    input wire clk,
    input wire rst_n,
    input wire start,
    input wire [1:0] mode,
    input wire [7:0] cmd,
    input wire [23:0] addr,
    input wire [31:0] tx_data,
    input wire [4:0] length,
    output reg spi_sck,
    output reg spi_cs_n,
    inout wire [3:0] spi_io,
    output reg [31:0] rx_data,
    output reg done,
    output reg busy
);

    // Parameter definitions
    localparam CLK_FREQ = 50_000_000;
    localparam SPI_CLOCK_DIV = 4;
    localparam DATA_BIT_WIDTH = 8;
    localparam ADDR_BIT_WIDTH = 24;
    localparam TX_DATA_WIDTH = 32;
    localparam MAX_LENGTH = 32;

    // State encoding
    localparam IDLE = 3'b000;
    localparam CMD_PHASE = 3'b001;
    localparam ADDR_PHASE = 3'b010;
    localparam DATA_PHASE = 3'b011;
    localparam READY = 3'b100;
    localparam DONE = 3'b101;

    // Internal signals
    reg [2:0] current_state, next_state;
    reg [DATA_BIT_WIDTH-1:0] shift_reg;
    reg [3:0] bit_count;
    reg [3:0] tx_ptr;
    reg [3:0] rx_ptr;
    reg [3:0] data_width;
    reg tx_active;
    reg rx_active;
    reg spi_data_in;
    reg [2:0] cmd_addr_done;
    reg [4:0] data_remaining;
    reg tx_en;
    reg rx_en;
    reg [31:0] tx_fifo;
    reg [31:0] rx_fifo;
    reg tx_fifo_valid;
    reg rx_fifo_valid;
    reg [4:0] tx_fifo_count;
    reg [4:0] rx_fifo_count;

    // State register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            current_state <= IDLE;
            shift_reg <= 8'h00;
            bit_count <= 4'd0;
            tx_ptr <= 4'd0;
            rx_ptr <= 4'd0;
            data_width <= 4'd0;
            tx_active <= 1'b0;
            rx_active <= 1'b0;
            cmd_addr_done <= 3'b000;
            data_remaining <= 5'd0;
            tx_en <= 1'b0;
            rx_en <= 1'b0;
            tx_fifo_count <= 5'd0;
            rx_fifo_count <= 5'd0;
            done <= 1'b0;
            busy <= 1'b0;
            rx_data <= 32'h00000000;
        end else begin
            current_state <= next_state;
            shift_reg <= shift_reg;
            bit_count <= bit_count;
            tx_ptr <= tx_ptr;
            rx_ptr <= rx_ptr;
            data_width <= data_width;
            tx_active <= tx_active;
            rx_active <= rx_active;
            cmd_addr_done <= cmd_addr_done;
            data_remaining <= data_remaining;
            tx_en <= tx_en;
            rx_en <= rx_en;
            tx_fifo_count <= tx_fifo_count;
            rx_fifo_count <= rx_fifo_count;
            done <= done;
            busy <= busy;
            rx_data <= rx_fifo[rx_fifo_count-1:0];
        end
    end

    // State encoding based on mode
    always @(*) begin
        case (mode)
            2'b00: data_width = 4'd1; // Single
            2'b01: data_width = 4'd2; // Dual
            2'b10: data_width = 4'd4; // Quad
            default: data_width = 4'd1;
        endcase
    end

    // Next state logic
    always @(*) begin
        case (current_state)
            IDLE: begin
                if (start) begin
                    next_state = CMD_PHASE;
                end else begin
                    next_state = IDLE;
                end
            end

            CMD_PHASE: begin
                if (cmd_addr_done == 3'b111) begin
                    next_state = ADDR_PHASE;
                end else begin
                    next_state = CMD_PHASE;
                end
            end

            ADDR_PHASE: begin
                if (cmd_addr_done == 3'b111) begin
                    next_state = DATA_PHASE;
                end else begin
                    next_state = ADDR_PHASE;
                end
            end

            DATA_PHASE: begin
                if (data_remaining == 5'd0) begin
                    next_state = READY;
                end else begin
                    next_state = DATA_PHASE;
                end
            end

            READY: begin
                if (tx_fifo_count > 0) begin
                    next_state = DATA_PHASE;
                end else begin
                    next_state = IDLE;
                end
            end

            DONE: begin
                next_state = IDLE;
            end
            default: next_state = IDLE;
        endcase
    end

    // Command and address bit shifting
    always @(*) begin
        if (current_state == CMD_PHASE && bit_count < 8) begin
            shift_reg = {shift_reg[6:0], cmd[7-bit_count]};
        end else if (current_state == ADDR_PHASE && bit_count < 24) begin
            shift_reg = {shift_reg[6:0], addr[23-bit_count]};
        end else if (current_state == DATA_PHASE && bit_count < data_width * 8) begin
            shift_reg = {shift_reg[6:0], tx_fifo[tx_ptr]};
        end else begin
            shift_reg = 8'h00;
        end
    end

    // Command and address phase completion
    always @(*) begin
        if (current_state == CMD_PHASE) begin
            if (bit_count == 8) begin
                cmd_addr_done = 3'b000;
            end else begin
                cmd_addr_done = 3'b000;
            end
        end else if (current_state == ADDR_PHASE) begin
            if (bit_count == 24) begin
                cmd_addr_done = 3'b111;
            end else begin
                cmd_addr_done = 3'b000;
            end
        end else if (current_state == DATA_PHASE) begin
            data_remaining = length;
            if (bit_count < data_width * 8) begin
                tx_fifo[tx_ptr] = shift_reg;
                tx_ptr = tx_ptr + 1;
                tx_en = 1'b1;
            end else begin
                tx_en = 1'b0;
                data_remaining = data_remaining - 1;
            end
            if (bit_count >= data_width * 8) begin
                data_remaining = data_remaining - 1;
            end
        end
    end

    // SPI clock generation
    always @(*) begin
        if (current_state == CMD_PHASE || current_state == ADDR_PHASE || current_state == DATA_PHASE) begin
            if (bit_count < (DATA_BIT_WIDTH * 8)) begin
                spi_sck = 1'b1;
            end else begin
                spi_sck = 1'b0;
            end
        end else begin
            spi_sck = 1'b0;
        end
    end

    // Chip select control
    always @(*) begin
        if (current_state == IDLE || current_state == DONE) begin
            spi_cs_n = 1'b1;
        end else begin
            spi_cs_n = 1'b0;
        end
    end

    // MISO data reception
    always @(*) begin
        if (current_state == CMD_PHASE && bit_count < 8) begin
            if (mode == 2'b00) begin
                spi_io[0] = 1'b0;
            end else if (mode == 2'b01) begin
                spi_io[0] = 1'b0;
                spi_io[1] = 1'b0;
            end else if (mode == 2'b10) begin
                spi_io[0] = 1'b0;
                spi_io[1] = 1'b0;
                spi_io[2] = 1'b0;
                spi_io[3] = 1'b0;
            end
        end else if (current_state == ADDR_PHASE && bit_count < 24) begin
            if (mode == 2'b00) begin
                spi_io[0] = 1'b0;
            end else if (mode == 2'b01) begin
                spi_io[0] = 1'b0;
                spi_io[1] = 1'b0;
            end else if (mode == 2'b10) begin
                spi_io[0] = 1'b0;
                spi_io[1] = 1'b0;
                spi_io[2] = 1'b0;
                spi_io[3] = 1'b0;
            end
        end else if (current_state == DATA_PHASE && bit_count < data_width * 8) begin
            if (mode == 2'b00) begin
                spi_io[0] = 1'b0;
            end else if (mode == 2'b01) begin // This line caused the syntax error.
                spi_io[0] = 1'b0;
                spi_io[1] = 1'b0;
            end else if (mode == 2'b10) begin
                spi_io[0] = 1'b0;
                spi_io[1] = 1'b0;
                spi_io[2] = 1'b0;
                spi_io[3] = 1'b0;
            end
        end else begin
            // tristate spi_io when not driving
            assign spi_io = 4'bz;
        end
    end
endmodule