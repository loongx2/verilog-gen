// VerilogMaker Generated Code
// Specification: Create a UART transmitter and receiver module (combined UART controller) with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), BAUD_RATE (default 115_200)
- Ports: clk, rst_n (synchronous active-low reset), uart_tx (output), uart_rx (input), tx_start (input), tx_data (8-bit input), tx_done (output), rx_data (8-bit output), rx_valid (output), rx_error (output for framing/parity error)
- Implement 8-N-1 UART protocol (8 data bits, no parity, 1 stop bit)
- Transmitter: shift out data LSB-first on tx_start, assert tx_done when complete
- Receiver: detect start bit on falling edge of uart_rx, sample at center of each bit, assemble 8 bits, assert rx_valid on stop bit
- Use synchronous active-low reset, non-blocking assignments for sequential logic
// Timestamp: 2026-04-16T17:53:06.247478
// Success: False
// Model: qwen3.5:9b
//

module uart_controller (
    input wire clk,
    input wire rst_n,
    input wire tx_start,
    input wire [7:0] tx_data,
    output reg tx_done,
    output wire uart_tx,
    input wire uart_rx,
    output reg [7:0] rx_data,
    output reg rx_valid,
    output reg rx_error
);

    // Parameters
    localparam CLK_FREQ = 50_000_000;
    localparam BAUD_RATE = 115_200;
    localparam CLK_PER_BIT = CLK_FREQ / BAUD_RATE;
    localparam TX_FIFO_DEPTH = 8;
    localparam RX_FIFO_DEPTH = 8;
    localparam UART_BIT_COUNT = 10; // 1 start + 8 data + 1 stop

    // State encoding
    localparam IDLE_TX = 4'd0;
    localparam TX_SHIFT = 4'd1;
    localparam TX_DONE = 4'd2;
    localparam IDLE_RX = 4'd3;
    localparam RX_START = 4'd4;
    localparam RX_SAMPLE = 4'd5;
    localparam RX_STOP = 4'd6;
    localparam RX_ERROR = 4'd7;

    // State registers
    reg [3:0] tx_state, tx_next_state;
    reg [3:0] rx_state, rx_next_state;
    reg [31:0] tx_bit_counter;
    reg [31:0] rx_bit_counter;
    reg [7:0] tx_data_reg;
    reg [7:0] rx_data_reg;
    reg tx_shift_count;
    reg rx_shift_count;
    reg tx_error;
    reg rx_error_reg;

    // Internal wires
    wire tx_state_idle;
    wire tx_state_shift;
    wire tx_state_done;
    wire rx_state_idle;
    wire rx_state_start;
    wire rx_state_sample;
    wire rx_state_stop;
    wire rx_state_error;

    // Baud rate divider counter
    reg [31:0] baud_counter;
    reg baud_divider;

    // TX Output
    reg tx_bit;

    // TX State Machine
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_state <= IDLE_TX;
            tx_bit_counter <= 0;
            tx_data_reg <= 0;
            tx_done <= 1'b0;
            tx_error <= 1'b0;
        end else begin
            tx_state <= tx_next_state;
        end
    end

    // TX Next State Logic
    always @(*) begin
        tx_next_state = IDLE_TX;
        case (tx_state)
            IDLE_TX:
                if (tx_start)
                    tx_next_state = TX_SHIFT;
                else
                    tx_next_state = IDLE_TX;
            TX_SHIFT:
                tx_next_state = TX_SHIFT;
            TX_DONE:
                tx_next_state = IDLE_TX;
            default:
                tx_next_state = IDLE_TX;
        endcase
    end

    // TX Bit Counter
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_bit_counter <= 0;
        end else begin
            tx_bit_counter <= tx_bit_counter + 1'b1;
        end
    end

    // TX Data Shift Logic
    always @(*) begin
        tx_bit = 1'b0;
        case (tx_state)
            IDLE_TX: tx_bit = 1'b0;
            TX_SHIFT: tx_bit = tx_data_reg[0];
            TX_DONE: tx_bit = 1'b0;
            default: tx_bit = 1'b0;
        endcase
    end

    // TX Output
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            uart_tx <= 1'b1;
            tx_done <= 1'b0;
            tx_error <= 1'b0;
        end else begin
            uart_tx <= tx_bit;
            tx_done <= (tx_state == TX_DONE) ? 1'b1 : 1'b0;
            tx_error <= tx_error_reg;
        end
    end

    // TX Error Flag
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_error_reg <= 1'b0;
        end else begin
            tx_error_reg <= tx_error;
        end
    end

    // RX State Machine
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_state <= IDLE_RX;
            rx_bit_counter <= 0;
            rx_data_reg <= 0;
            rx_valid <= 1'b0;
            rx_error_reg <= 1'b0;
        end else begin
            rx_state <= rx_next_state;
        end
    end

    // RX Next State Logic
    always @(*) begin
        rx_next_state = IDLE_RX;
        case (rx_state)
            IDLE_RX:
                if (uart_rx == 1'b0)
                    rx_next_state = RX_START;
                else
                    rx_next_state = IDLE_RX;
            RX_START:
                rx_next_state = RX_SAMPLE;
            RX_SAMPLE:
                rx_next_state = RX_SAMPLE;
            RX_STOP:
                rx_next_state = IDLE_RX;
            RX_ERROR:
                rx_next_state = IDLE_RX;
            default:
                rx_next_state = IDLE_RX;
        endcase
    end

    // RX Bit Counter
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_bit_counter <= 0;
        end else begin
            rx_bit_counter <= rx_bit_counter + 1'b1;
        end
    end

    // RX Data Sampling
    always @(*) begin
        case (rx_state)
            IDLE_RX: rx_data_reg[0] = 1'b0;
            RX_START: rx_data_reg[1] = uart_rx;
            RX_SAMPLE: rx_data_reg[2 + rx_bit_counter - 1] = uart_rx;
            RX_STOP: rx_data_reg[9] = uart_rx;
            RX_ERROR: rx_data_reg[9] = 1'b1;
            default: rx_data_reg[0] = 1'b0;
        endcase
    end

    // RX Shift Counter
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_shift_count <= 0;
        end else begin
            rx_shift_count <= rx_shift_count + 1'b1;
        end
    end

    // RX Data Output (reverse order)
    always @(*) begin
        rx_data = 0;
        for (integer i = 0; i < 8; i = i + 1) begin
            rx_data[i] = rx_data_reg[rx_shift_count + i];
        end
    end

    // RX Valid Output
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_valid <= 1'b0;
            rx_error <= 1'b0;
        end else begin
            rx_valid <= (rx_state == RX_STOP) ? 1'b1 : 1'b0;
            rx_error <= (rx_state == RX_ERROR) ? 1'b1 : 1'b0;
        end
    end

    // RX Error Flag
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_error_reg <= 1'b0;
        end else begin
            rx_error_reg <= rx_error;
        end
    end

    // RX Error Detection
    always @(*) begin
        rx_error = 1'b0;
        case (rx_state)
            IDLE_RX: rx_error = 1'b0;
            RX_START: rx_error = 1'b0;
            RX_SAMPLE: rx_error = 1'b0;
            RX_STOP: rx_error = 1'b0;
            RX_ERROR: rx_error = 1'b1;
            default: rx_error = 1'b0;
        endcase
    end

    // RX Reset Logic
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_state <= IDLE_RX;
            rx_bit_counter <= 0;
            rx_data_reg <= 0;
            rx_valid <= 1'b0;
            rx_error_reg <= 1'b0;
        end else begin
            rx_state <= rx_next_state;
        end
    end

    // RX Error Reset Logic
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_error_reg <= 1'b0;
        end else begin
            rx_error_reg <= rx_error;
        end
    end

    // RX Valid Output
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_valid <= 1'b0;
            rx_error <= 1'b0;
        end else begin
            rx_valid <= (rx_state == RX_STOP) ? 1'b1 : 1'b0;
            rx_error <= rx_error_reg;
        end
    end

    // RX Error Reset Logic
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_error_reg <= 1'b0;
        end else begin
            rx_error_reg <= rx_error;
        end
    end

    // TX Data Register
    always @(*) begin
        tx_data_reg = tx_data;
    end

    // TX Done Output
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_done <= 1'b0;
        end else begin
            tx_done <= (tx_state == TX_DONE) ? 1'b1 : 1'b0;
        end
    end

endmodule