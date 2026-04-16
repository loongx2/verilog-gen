"""
Vector Database for Verilog Knowledge - FAISS-based retrieval system.

Stores and retrieves:
- Verilog code snippets and patterns
- Module specifications and interfaces
- Common design patterns (FSMs, counters, ALUs, etc.)
- Signal naming conventions and protocols
- Verification patterns and testbench templates
"""

import json
import logging
import os
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

try:
    import faiss
    HAS_FAISS = True
except ImportError:
    HAS_FAISS = False

try:
    from sentence_transformers import SentenceTransformer
    HAS_SENTENCE_TRANSFORMERS = True
except ImportError:
    HAS_SENTENCE_TRANSFORMERS = False


class VerilogKnowledgeBase:
    """
    FAISS-based vector database for Verilog/HDL knowledge.
    
    Provides semantic search over:
    1. Code snippets and templates
    2. Module specifications
    3. Design patterns
    4. Signal conventions
    5. Verification patterns
    
    Usage:
        kb = VerilogKnowledgeBase()
        kb.load_default_knowledge()
        results = kb.search("Create a FIFO buffer with depth 16")
    """
    
    def __init__(
        self,
        embedding_model: str = "all-MiniLM-L6-v2",
        dimension: int = 384,
        persist_dir: Optional[str] = None
    ):
        if not HAS_FAISS:
            raise ImportError("faiss-cpu not installed. Run: pip install faiss-cpu")
        if not HAS_SENTENCE_TRANSFORMERS:
            raise ImportError("sentence-transformers not installed. Run: pip install sentence-transformers")

        self.embedding_model_name = embedding_model
        self.dimension = dimension
        self.persist_dir = persist_dir

        # Initialize embedding model
        import logging
        transformers_logger = logging.getLogger("sentence_transformers.SentenceTransformer")
        transformers_logger.setLevel(logging.WARNING)  # Suppress info messages like device selection

        # Try offline-first to speed up startup after first download
        try:
            self._encoder = SentenceTransformer(embedding_model, local_files_only=True, device="cpu")
        except (OSError, ValueError):
            # Fallback to online mode if model not cached yet
            self._encoder = SentenceTransformer(embedding_model, device="cpu")

        # Initialize FAISS index (L2 distance)
        self._index = faiss.IndexFlatL2(dimension)

        # Storage for documents
        self._documents: list[dict] = []
        self._metadata: list[dict] = []

        # Load persisted data if exists
        if persist_dir and os.path.exists(persist_dir):
            self._load(persist_dir)

    def add_document(
        self,
        text: str,
        category: str,
        metadata: Optional[dict] = None
    ):
        """
        Add a document to the knowledge base.
        
        Args:
            text: The document text (code snippet, description, etc.)
            category: Category (code_snippet, pattern, spec, signal, verification)
            metadata: Additional metadata
        """
        # Generate embedding
        embedding = self._encoder.encode([text])
        
        # Add to FAISS index
        self._index.add(np.array(embedding).astype("float32"))
        
        # Store document
        self._documents.append({
            "id": len(self._documents),
            "text": text,
            "category": category
        })
        self._metadata.append(metadata or {})
        
        logger.debug(f"Added document ID {len(self._documents)-1} in category '{category}'")

    def search(
        self,
        query: str,
        k: int = 5,
        category_filter: Optional[str] = None
    ) -> list[dict]:
        """
        Search for relevant documents.
        
        Args:
            query: Search query
            k: Number of results
            category_filter: Optional filter by category
            
        Returns:
            List of relevant documents with scores
        """
        if self._index.ntotal == 0:
            logger.warning("Knowledge base is empty")
            return []
        
        # Generate query embedding
        query_embedding = self._encoder.encode([query])
        query_vec = np.array(query_embedding).astype("float32")
        
        # Search
        k_actual = min(k, self._index.ntotal)
        distances, indices = self._index.search(query_vec, k_actual)
        
        # Collect results
        results = []
        for i, idx in enumerate(indices[0]):
            if idx == -1:
                continue
            
            doc = self._documents[idx]
            
            # Apply category filter
            if category_filter and doc["category"] != category_filter:
                continue
            
            results.append({
                "id": doc["id"],
                "text": doc["text"],
                "category": doc["category"],
                "score": float(distances[0][i]),
                "metadata": self._metadata[idx]
            })
        
        return results

    def search_by_category(
        self,
        query: str,
        categories: list[str],
        k_per_category: int = 3
    ) -> list[dict]:
        """
        Search across multiple categories, returning top-k per category.
        
        Useful for retrieving code patterns, signal specs, and verification
        patterns in a single query.
        """
        all_results = []
        for category in categories:
            results = self.search(query, k=k_per_category, category_filter=category)
            all_results.extend(results)
        
        # Sort by score and return
        return sorted(all_results, key=lambda x: x["score"])

    def load_default_knowledge(self):
        """Load built-in Verilog knowledge base with common patterns and snippets.

        Only adds default documents if the knowledge base is currently empty
        (i.e., nothing was loaded from persistence). This prevents duplicate
        documents on subsequent runs.
        """
        # Skip if already populated (loaded from persistence)
        if self._index.ntotal > 0:
            logger.debug(f"Knowledge base already has {self._index.ntotal} documents, skipping defaults")
            return

        knowledge_entries = self._get_default_knowledge()

        for entry in knowledge_entries:
            self.add_document(
                text=entry["text"],
                category=entry["category"],
                metadata=entry.get("metadata", {})
            )

        logger.info(f"Loaded {len(knowledge_entries)} default knowledge entries")

        # Persist if configured
        if self.persist_dir:
            self._save(self.persist_dir)

    def _get_default_knowledge(self) -> list[dict]:
        """Default Verilog knowledge base entries."""
        return [
            # === Basic Module Templates ===
            {
                "category": "code_snippet",
                "text": """module basic_module (
    input wire clk,
    input wire rst_n,
    input wire [DATA_WIDTH-1:0] data_in,
    output reg [DATA_WIDTH-1:0] data_out
);
    parameter DATA_WIDTH = 8;
    
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            data_out <= {DATA_WIDTH{1'b0}};
        end else begin
            data_out <= data_in;
        end
    end
endmodule""",
                "metadata": {"type": "template", "pattern": "synchronous_register"}
            },
            
            {
                "category": "code_snippet",
                "text": """module counter #(
    parameter WIDTH = 8,
    parameter MAX_VAL = 255
)(
    input wire clk,
    input wire rst_n,
    input wire enable,
    output reg [WIDTH-1:0] count,
    output reg overflow
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count <= {WIDTH{1'b0}};
            overflow <= 1'b0;
        end else if (enable) begin
            if (count >= MAX_VAL) begin
                count <= {WIDTH{1'b0}};
                overflow <= 1'b1;
            end else begin
                count <= count + 1;
                overflow <= 1'b0;
            end
        end
    end
endmodule""",
                "metadata": {"type": "template", "pattern": "counter"}
            },
            
            {
                "category": "code_snippet",
                "text": """module fifo #(
    parameter DATA_WIDTH = 8,
    parameter FIFO_DEPTH = 16,
    parameter ADDR_WIDTH = $clog2(FIFO_DEPTH)
)(
    input wire clk,
    input wire rst_n,
    input wire write_en,
    input wire [DATA_WIDTH-1:0] write_data,
    input wire read_en,
    output reg [DATA_WIDTH-1:0] read_data,
    output reg full,
    output reg empty
);
    reg [DATA_WIDTH-1:0] mem [0:FIFO_DEPTH-1];
    reg [ADDR_WIDTH:0] write_ptr;
    reg [ADDR_WIDTH:0] read_ptr;
    
    assign full = (write_ptr[ADDR_WIDTH-1:0] == read_ptr[ADDR_WIDTH-1:0]) && 
                  (write_ptr[ADDR_WIDTH] != read_ptr[ADDR_WIDTH]);
    assign empty = (write_ptr == read_ptr);
    
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            write_ptr <= {ADDR_WIDTH+1{1'b0}};
            read_ptr <= {ADDR_WIDTH+1{1'b0}};
        end else begin
            if (write_en && !full) begin
                mem[write_ptr[ADDR_WIDTH-1:0]] <= write_data;
                write_ptr <= write_ptr + 1;
            end
            if (read_en && !empty) begin
                read_data <= mem[read_ptr[ADDR_WIDTH-1:0]];
                read_ptr <= read_ptr + 1;
            end
        end
    end
endmodule""",
                "metadata": {"type": "template", "pattern": "fifo"}
            },
            
            {
                "category": "code_snippet",
                "text": """module alu #(
    parameter DATA_WIDTH = 32
)(
    input wire [DATA_WIDTH-1:0] operand_a,
    input wire [DATA_WIDTH-1:0] operand_b,
    input wire [3:0] alu_control,
    output reg [DATA_WIDTH-1:0] result,
    output reg zero,
    output reg carry_out,
    output reg overflow
);
    localparam ADD = 4'b0000;
    localparam SUB = 4'b0001;
    localparam AND = 4'b0010;
    localparam OR  = 4'b0011;
    localparam XOR = 4'b0100;
    localparam SLT = 4'b0101;
    localparam SLL = 4'b0110;
    localparam SRL = 4'b0111;
    localparam SRA = 4'b1000;
    
    always @(*) begin
        carry_out = 1'b0;
        overflow = 1'b0;
        case (alu_control)
            ADD: begin
                {carry_out, result} = operand_a + operand_b;
                overflow = (^result) & (^operand_a) & (^operand_b);
            end
            SUB: begin
                {carry_out, result} = operand_a - operand_b;
            end
            AND: result = operand_a & operand_b;
            OR:  result = operand_a | operand_b;
            XOR: result = operand_a ^ operand_b;
            SLT: result = ($signed(operand_a) < $signed(operand_b)) ? 1 : 0;
            SLL: result = operand_a << operand_b[4:0];
            SRL: result = operand_a >> operand_b[4:0];
            SRA: result = $signed(operand_a) >>> operand_b[4:0];
            default: result = {DATA_WIDTH{1'b0}};
        endcase
        zero = (result == {DATA_WIDTH{1'b0}});
    end
endmodule""",
                "metadata": {"type": "template", "pattern": "alu"}
            },
            
            {
                "category": "code_snippet",
                "text": """module mealy_fsm (
    input wire clk,
    input wire rst_n,
    input wire input_signal,
    output reg output_signal
);
    parameter IDLE = 2'b00;
    parameter STATE_A = 2'b01;
    parameter STATE_B = 2'b10;
    
    reg [1:0] current_state, next_state;
    
    // State register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            current_state <= IDLE;
        end else begin
            current_state <= next_state;
        end
    end
    
    // Next state logic (combinational)
    always @(*) begin
        case (current_state)
            IDLE: next_state = input_signal ? STATE_A : IDLE;
            STATE_A: next_state = input_signal ? STATE_B : IDLE;
            STATE_B: next_state = input_signal ? STATE_B : IDLE;
            default: next_state = IDLE;
        endcase
    end
    
    // Output logic (Mealy - depends on state AND input)
    always @(*) begin
        case (current_state)
            IDLE: output_signal = 1'b0;
            STATE_A: output_signal = input_signal ? 1'b1 : 1'b0;
            STATE_B: output_signal = 1'b1;
            default: output_signal = 1'b0;
        endcase
    end
endmodule""",
                "metadata": {"type": "template", "pattern": "mealy_fsm"}
            },
            
            {
                "category": "code_snippet",
                "text": """module moore_fsm (
    input wire clk,
    input wire rst_n,
    input wire input_signal,
    output reg output_signal
);
    parameter IDLE = 2'b00;
    parameter STATE_A = 2'b01;
    parameter STATE_B = 2'b10;
    
    reg [1:0] current_state, next_state;
    
    // State register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            current_state <= IDLE;
        end else begin
            current_state <= next_state;
        end
    end
    
    // Next state logic
    always @(*) begin
        case (current_state)
            IDLE: next_state = input_signal ? STATE_A : IDLE;
            STATE_A: next_state = input_signal ? STATE_B : IDLE;
            STATE_B: next_state = input_signal ? STATE_B : IDLE;
            default: next_state = IDLE;
        endcase
    end
    
    // Output logic (Moore - depends ONLY on state)
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            output_signal <= 1'b0;
        end else begin
            case (current_state)
                IDLE: output_signal <= 1'b0;
                STATE_A: output_signal <= 1'b0;
                STATE_B: output_signal <= 1'b1;
                default: output_signal <= 1'b0;
            endcase
        end
    end
endmodule""",
                "metadata": {"type": "template", "pattern": "moore_fsm"}
            },
            
            # === Design Patterns ===
            {
                "category": "pattern",
                "text": "Synchronous reset pattern: always @(posedge clk or negedge rst_n) begin if (!rst_n) ... Use non-blocking assignments (<=) for sequential logic. Initialize all registers to known state on reset.",
                "metadata": {"type": "design_rule", "importance": "critical"}
            },
            
            {
                "category": "pattern",
                "text": "Combinational logic pattern: always @(*) begin ... Use blocking assignments (=) for combinational logic. Ensure all paths are covered to avoid latches. Set default values before case/if statements.",
                "metadata": {"type": "design_rule", "importance": "critical"}
            },
            
            {
                "category": "pattern",
                "text": "One-hot FSM encoding: parameter IDLE = 3'b001, STATE_A = 3'b010, STATE_B = 3'b100. Faster decode but more flip-flops. Good for control-dominated designs with few states.",
                "metadata": {"type": "design_pattern", "pattern": "one_hot_encoding"}
            },
            
            {
                "category": "pattern",
                "text": "Pipeline stage pattern: Register inputs at each stage boundary. Use non-blocking assignments. Insert pipeline registers to break critical paths. Each stage should have balanced combinational logic depth.",
                "metadata": {"type": "design_pattern", "pattern": "pipelining"}
            },
            
            # === Signal Conventions ===
            {
                "category": "signal",
                "text": "Active-low reset convention: Signal named rst_n or reset_n indicates active-low reset. Synchronous: always @(posedge clk or negedge rst_n). Asynchronous: always @(posedge clk, negedge rst_n). Use _n suffix for active-low signals.",
                "metadata": {"type": "naming_convention"}
            },
            
            {
                "category": "signal",
                "text": "Handshake protocol: Valid/ready handshake uses valid (data valid) and ready (receiver ready) signals. Source asserts valid when data is ready. Sink asserts ready when it can accept data. Transfer occurs when both valid and ready are high.",
                "metadata": {"type": "protocol", "pattern": "valid_ready"}
            },
            
            {
                "category": "signal",
                "text": "APB bus protocol: Address Phase (PADDR, PWRITE, PSEL, PENABLE) followed by Data Phase (PRDATA, PWDATA, PREADY, PSLVERR). Single-word transfers. Simple low-power peripheral interface.",
                "metadata": {"type": "protocol", "pattern": "apb"}
            },
            
            {
                "category": "signal",
                "text": "AXI4-Lite interface: Read channel (ARADDR, ARVALID, ARREADY, RDATA, RVALID, RREADY) and Write channel (AWADDR, AWVALID, AWREADY, WDATA, WVALID, WREADY, BRESP, BVALID, BREADY). Supports burst transfers, out-of-order completion.",
                "metadata": {"type": "protocol", "pattern": "axi4_lite"}
            },
            
            # === Verification Patterns ===
            {
                "category": "verification",
                "text": """Basic testbench structure:
module tb_module;
    reg clk;
    reg rst_n;
    reg [7:0] stimulus;
    wire [7:0] response;
    
    // Clock generation
    initial clk = 0;
    always #5 clk = ~clk;  // 100MHz clock
    
    // DUT instantiation
    dut_module dut (
        .clk(clk),
        .rst_n(rst_n),
        .data_in(stimulus),
        .data_out(response)
    );
    
    // Test sequence
    initial begin
        rst_n = 0;
        #20;
        rst_n = 1;
        #10;
        // Apply test vectors
        stimulus = 8'hAA;
        #10;
        stimulus = 8'h55;
        #10;
        $finish;
    end
    
    // Monitoring
    initial begin
        $monitor("Time=%0t clk=%b rst=%b in=%h out=%h", 
                 $time, clk, rst_n, stimulus, response);
    end
endmodule""",
                "metadata": {"type": "testbench_template"}
            },
            
            {
                "category": "verification",
                "text": "Self-checking testbench: Compare DUT output with expected values. Use $display for pass/fail messages. Track pass/fail counts. Use $fatal for critical errors. Generate coverage reports. Example: if (response !== expected) $display(\"FAIL: expected %h got %h\", expected, response); else $display(\"PASS\");",
                "metadata": {"type": "verification_pattern"}
            },
            
            # === Common Modules ===
            {
                "category": "code_snippet",
                "text": """module shift_register #(
    parameter WIDTH = 8,
    parameter DEPTH = 4
)(
    input wire clk,
    input wire rst_n,
    input wire shift_en,
    input wire shift_in,
    output wire shift_out
);
    reg [WIDTH-1:0] shift_reg [0:DEPTH-1];
    integer i;
    
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            for (i = 0; i < DEPTH; i = i + 1)
                shift_reg[i] <= {WIDTH{1'b0}};
        end else if (shift_en) begin
            for (i = DEPTH-1; i > 0; i = i - 1)
                shift_reg[i] <= shift_reg[i-1];
            shift_reg[0] <= {WIDTH-1{1'b0}, shift_in};
        end
    end
    
    assign shift_out = shift_reg[DEPTH-1][WIDTH-1];
endmodule""",
                "metadata": {"type": "template", "pattern": "shift_register"}
            },
            
            {
                "category": "code_snippet",
                "text": """module debounce #(
    parameter COUNT_WIDTH = 16
)(
    input wire clk,
    input wire rst_n,
    input wire noisy_signal,
    output reg stable_signal
);
    reg [COUNT_WIDTH-1:0] counter;
    reg prev_signal;
    
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            counter <= {COUNT_WIDTH{1'b0}};
            stable_signal <= 1'b0;
            prev_signal <= 1'b0;
        end else begin
            if (noisy_signal != prev_signal) begin
                counter <= {COUNT_WIDTH{1'b0}};  // Reset counter on change
            end else if (counter < {COUNT_WIDTH{1'b1}}) begin
                counter <= counter + 1;
                if (counter == {COUNT_WIDTH{1'b1}} - 1) begin
                    stable_signal <= noisy_signal;  // Signal stable, update output
                end
            end
            prev_signal <= noisy_signal;
        end
    end
endmodule""",
                "metadata": {"type": "template", "pattern": "debounce"}
            },
            
            {
                "category": "pattern",
                "text": "Clock domain crossing (CDC): Use synchronizer flip-flops (2 or 3 FFs) for single-bit signals. Use gray codes for counters crossing domains. Use asynchronous FIFO for multi-bit data. Never use combinatorial logic directly before synchronizer.",
                "metadata": {"type": "design_rule", "importance": "critical"}
            },
            
            {
                "category": "pattern",
                "text": "Gray code counter: Each increment changes only one bit. Useful for FIFO pointers and CDC. Binary to Gray: gray = binary ^ (binary >> 1). Gray to Binary: iterate XOR from MSB to LSB.",
                "metadata": {"type": "design_pattern", "pattern": "gray_code"}
            },
        ]

    def _save(self, directory: str):
        """Persist the knowledge base to disk."""
        os.makedirs(directory, exist_ok=True)
        
        # Save FAISS index
        faiss.write_index(self._index, os.path.join(directory, "faiss_index.bin"))
        
        # Save documents and metadata
        with open(os.path.join(directory, "documents.json"), "w") as f:
            json.dump(self._documents, f)
        with open(os.path.join(directory, "metadata.json"), "w") as f:
            json.dump(self._metadata, f)
        
        logger.info(f"Knowledge base saved to {directory}")

    def _load(self, directory: str):
        """Load the knowledge base from disk."""
        index_path = os.path.join(directory, "faiss_index.bin")
        docs_path = os.path.join(directory, "documents.json")
        meta_path = os.path.join(directory, "metadata.json")
        
        if os.path.exists(index_path):
            self._index = faiss.read_index(index_path)
        
        if os.path.exists(docs_path):
            with open(docs_path, "r") as f:
                self._documents = json.load(f)
        
        if os.path.exists(meta_path):
            with open(meta_path, "r") as f:
                self._metadata = json.load(f)
        
        logger.info(f"Knowledge base loaded from {directory} ({self._index.ntotal} documents)")

    @property
    def size(self) -> int:
        return self._index.ntotal
