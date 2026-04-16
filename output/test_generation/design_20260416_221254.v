// VerilogMaker Generated Code
// Specification: Create a UART transmitter and receiver module (combined UART controller) with the following interface and behavior:
- Parameters: CLK_FREQ (default 50_000_000), BAUD_RATE (default 115_200)
- Ports: clk, rst_n (synchronous active-low reset), uart_tx (output), uart_rx (input), tx_start (input), tx_data (8-bit input), tx_done (output), rx_data (8-bit output), rx_valid (output), rx_error (output for framing/parity error)
- Implement 8-N-1 UART protocol (8 data bits, no parity, 1 stop bit)
- Transmitter: shift out data LSB-first on tx_start, assert tx_done when complete
- Receiver: detect start bit on falling edge of uart_rx, sample at center of each bit, assemble 8 bits, assert rx_valid on stop bit
- Use synchronous active-low reset, non-blocking assignments for sequential logic
// Timestamp: 2026-04-16T22:11:24.243956
// Success: True
// Model: qwen3.5:9b
//

module uart_controller #(
    parameter CLK_FREQ = 50_000_000,
    parameter BAUD_RATE = 115_200
)(
    input wire clk,
    input wire rst_n,
    output reg uart_tx,
    input wire uart_rx,
    input wire tx_start,
    input wire [7:0] tx_data,
    output reg tx_done,
    output reg [7:0] rx_data,
    output reg rx_valid,
    output reg rx_error
);
    
    localparam [21:0] BIT_COUNT = CLK_FREQ / BAUD_RATE;
    localparam [21:0] STOP_BIT_COUNT = BIT_COUNT;
    
    // State encoding
    parameter IDLE = 3'd0;
    parameter TX_START = 3'd1;
    parameter TX_DATA = 3'd2;
    parameter TX_STOP = 3'd3;
    parameter RX_IDLE = 3'd4;
    parameter RX_START = 3'd5;
    parameter RX_DATA = 3'd6;
    parameter RX_STOP = 3'd7;
    
    reg [2:0] current_state, next_state;
    reg [21:0] bit_counter;
    reg [7:0] rx_shift_reg;
    reg rx_bit_count;
    reg tx_bit_count;
    reg tx_bit_index;
    reg [7:0] rx_data_valid_count;
    
    // State register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            current_state <= IDLE;
            bit_counter <= 0;
            rx_shift_reg <= 0;
            rx_bit_count <= 0;
            rx_data_valid_count <= 0;
            tx_bit_index <= 0;
            tx_bit_count <= 0;
            tx_done <= 0;
            rx_valid <= 0;
            rx_error <= 0;
            uart_tx <= 1'b1;
        end else begin
            current_state <= next_state;
            bit_counter <= bit_counter + 1'b1;
        end
    end
    
    // Next state logic
    always @(*) begin
        case (current_state)
            IDLE: next_state = tx_start ? TX_START : IDLE;
            TX_START: next_state = TX_DATA;
            TX_DATA: 
                if (tx_bit_count < 8) next_state = TX_DATA;
                else next_state = TX_STOP;
            TX_STOP: 
                if (bit_counter < STOP_BIT_COUNT) next_state = TX_STOP;
                else next_state = IDLE;
            RX_IDLE: next_state = RX_IDLE;
            RX_START: 
                if (bit_counter < STOP_BIT_COUNT) next_state = RX_DATA;
                else next_state = RX_STOP;
            RX_DATA:
                if (rx_bit_count < 8) next_state = RX_DATA;
                else next_state = RX_STOP;
            RX_STOP: 
                if (bit_counter < STOP_BIT_COUNT) next_state = RX_STOP;
                else next_state = RX_IDLE;
            default: next_state = IDLE;
        endcase
    end
    
    // Output logic for uart_tx (transmitter)
    always @(*) begin
        case (current_state)
            IDLE: uart_tx = 1'b1;
            TX_START: uart_tx = 1'b0;
            TX_DATA: uart_tx = tx_data[tx_bit_index];
            TX_STOP: uart_tx = 1'b1;
            RX_IDLE: uart_tx = 1'b1;
            RX_START: uart_tx = 1'b1;
            RX_DATA: uart_tx = 1'b1;
            RX_STOP: uart_tx = 1'b1;
            default: uart_tx = 1'b1;
        endcase
    end
    
    // Receiver shift register
    always @(*) begin
        if (current_state == RX_DATA) begin
            rx_shift_reg = {uart_rx, rx_shift_reg[7:1]};
        end else begin
            rx_shift_reg = {uart_rx, rx_shift_reg[7:1]};
        end
    end
    
    // Bit counter reset logic
    always @(*) begin
        if (bit_counter >= BIT_COUNT) begin
            bit_counter = 0;
            if (current_state == RX_START || current_state == RX_DATA) begin
                rx_bit_count = rx_bit_count + 1'b1;
            end
            if (current_state == TX_DATA) begin
                tx_bit_count = tx_bit_count + 1'b1;
                tx_bit_index = tx_bit_index + 1'b1;
            end
        end
    end
    
    // Output logic for rx_data, rx_valid, rx_error
    always @(*) begin
        rx_data = 8'd0;
        rx_valid = 0;
        rx_error = 0;
        
        if (current_state == RX_STOP) begin
            if (bit_counter >= STOP_BIT_COUNT) begin
                rx_data = rx_shift_reg;
                rx_valid = 1;
                rx_bit_count = 0;
            end else begin
                rx_error = 1;
            end
        end
    end
    
    // TX completion flag
    always @(*) begin
        tx_done = 0;
        if (current_state == TX_STOP && bit_counter >= STOP_BIT_COUNT) begin
            tx_done = 1;
        end
    end
    
endmodule