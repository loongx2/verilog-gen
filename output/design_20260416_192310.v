// VerilogMaker Generated Code
// Specification: Create a UART transmitter and receiver module (combined UART controller) with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), BAUD_RATE (default 115_200)
- Ports: clk, rst_n (synchronous active-low reset), uart_tx (output), uart_rx (input), tx_start (input), tx_data (8-bit input), tx_done (output), rx_data (8-bit output), rx_valid (output), rx_error (output for framing/parity error)
- Implement 8-N-1 UART protocol (8 data bits, no parity, 1 stop bit)
- Transmitter: shift out data LSB-first on tx_start, assert tx_done when complete
- Receiver: detect start bit on falling edge of uart_rx, sample at center of each bit, assemble 8 bits, assert rx_valid on stop bit
- Use synchronous active-low reset, non-blocking assignments for sequential logic
// Timestamp: 2026-04-16T19:21:12.154146
// Success: True
// Model: gemini-2.5-flash
//

module uart_controller #(
    parameter CLK_FREQ = 50_000_000,
    parameter BAUD_RATE = 115_200
) (
    input wire clk,
    input wire rst_n,
    output reg  uart_tx,
    input wire uart_rx,
    input wire tx_start,
    input wire [7:0] tx_data,
    output reg  tx_done,
    output reg  [7:0] rx_data,
    output reg  rx_valid,
    output reg  rx_error
);

    // Baud rate counter bits (log2(434) ≈ 9 bits)
    localparam BIT_COUNTER_WIDTH = 10;
    localparam COUNT_PER_BIT = CLK_FREQ / BAUD_RATE;

    // State encoding for transmitter
    parameter TX_IDLE = 3'b000;
    parameter TX_SHIFTING = 3'b001;
    parameter TX_DONE = 3'b010;
    reg [2:0] tx_state, tx_next_state;

    // State encoding for receiver
    parameter RX_IDLE = 3'b000;
    parameter RX_START = 3'b001;
    parameter RX_RECEIVING = 3'b010;
    parameter RX_STOP = 3'b011;
    parameter RX_ERROR = 3'b100;
    reg [2:0] rx_state, rx_next_state;

    // Baud rate counter
    reg [BIT_COUNTER_WIDTH-1:0] bit_counter;
    reg bit_counter_inc;

    // Data bit counter for receiver (8 bits)
    reg [3:0] rx_bit_count;

    // Internal signals
    reg tx_data_valid;
    reg tx_shift_count;

    // ============================================================
    // Baud Rate Counter Logic
    // ============================================================
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bit_counter <= {1'b0, {BIT_COUNTER_WIDTH-1{1'b0}}};
            bit_counter_inc <= 1'b0;
        end else begin
            bit_counter_inc <= (bit_counter == COUNT_PER_BIT);
            if (bit_counter_inc) begin
                bit_counter <= {1'b0, {BIT_COUNTER_WIDTH-1{1'b0}}};
            end else begin
                bit_counter <= bit_counter + 1;
            end
        end
    end

    // ============================================================
    // Transmitter Next State Logic
    // ============================================================
    always @(*) begin
        tx_next_state = tx_state;
        case (tx_state)
            TX_IDLE: begin
                tx_next_state = tx_start ? TX_SHIFTING : TX_IDLE;
            end
            TX_SHIFTING: begin
                tx_next_state = (tx_shift_count == 8) ? TX_DONE : TX_SHIFTING;
            end
            TX_DONE: begin
                tx_next_state = tx_start ? TX_SHIFTING : TX_IDLE;
            end
            default: begin
                tx_next_state = TX_IDLE;
            end
        endcase
    end

    // ============================================================
    // Receiver Next State Logic
    // ============================================================
    always @(*) begin
        rx_next_state = rx_state;
        case (rx_state)
            RX_IDLE: begin
                if (uart_rx) begin
                    rx_next_state = RX_START;
                end
            end
            RX_START: begin
                if (!uart_rx) begin
                    rx_next_state = RX_RECEIVING;
                end else begin
                    rx_next_state = RX_START;
                end
            end
            RX_RECEIVING: begin
                if (uart_rx) begin
                    rx_next_state = RX_STOP;
                end else begin
                    rx_next_state = RX_RECEIVING;
                end
            end
            RX_STOP: begin
                rx_next_state = RX_IDLE;
            end
            RX_ERROR: begin
                rx_next_state = RX_IDLE;
            end
            default: begin
                rx_next_state = RX_IDLE;
            end
        endcase
    end

    // ============================================================
    // State Registers
    // ============================================================
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_state <= TX_IDLE;
            tx_shift_count <= 0;
            rx_state <= RX_IDLE;
            rx_bit_count <= 0;
            rx_data <= 0;
            rx_valid <= 0;
            rx_error <= 0;
            tx_done <= 0;
            tx_data_valid <= 0;
        end else begin
            tx_state <= tx_next_state;
            rx_state <= rx_next_state;
        end
    end

    // ============================================================
    // Transmitter Output Logic (combinational)
    // ============================================================
    always @(*) begin
        if (tx_state == TX_SHIFTING) begin
            uart_tx = tx_shift_count;
        end else begin
            uart_tx = 1'b0;
        end
    end

    // ============================================================
    // Receiver Data Assembly Logic (combinational)
    // ============================================================
    always @(*) begin
        if (rx_state == RX_RECEIVING) begin
            if (uart_rx) begin
                rx_data[rx_bit_count - 1] = 1'b1;
            end else begin
                rx_data[rx_bit_count - 1] = 1'b0;
            end
        end else begin
            rx_data = 8'b0;
        end
    end

    // ============================================================
    // Receiver Valid and Error Output Logic (combinational)
    // ============================================================
    always @(*) begin
        if (rx_state == RX_STOP) begin
            rx_valid = 1'b1;
            rx_error = 1'b0;
        end else begin
            rx_valid = 1'b0;
            rx_error = 1'b0;
        end
    end

    // ============================================================
    // Transmitter Shift Count Register
    // ============================================================
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_shift_count <= 0;
        end else begin
            if (tx_state == TX_SHIFTING) begin
                tx_shift_count <= tx_shift_count + 1;
            end
        end
    end

    // ============================================================
    // Transmitter Data Output
    // ============================================================
    always @(*) begin
        if (tx_state == TX_SHIFTING) begin
            tx_data_valid = 1'b1;
        end else begin
            tx_data_valid = 1'b0;
        end
    end

    // ============================================================
    // Frame Error Detection (Framing Error)
    // ============================================================
    always @(*) begin
        if (rx_state == RX_STOP && !uart_rx) begin
            rx_error = 1'b0;
        end else if (rx_state == RX_RECEIVING && uart_rx) begin
            rx_error = 1'b1;
        end else begin
            rx_error = 1'b0;
        end
    end

    // ============================================================
    // Transmitter Done Signal
    // ============================================================
    always @(*) begin
        if (tx_state == TX_DONE) begin
            tx_done = 1'b1;
        end else begin
            tx_done = 1'b0;
        end
    end

endmodule