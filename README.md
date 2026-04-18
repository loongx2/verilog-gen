# VerilogMaker

AI-powered Verilog code generation using ReAct agents and local LLMs.

## Overview

VerilogMaker is a multi-agent framework for automated RTL code generation that implements the **ReAct** (Reasoning + Acting) paradigm. It synergizes reasoning and action in an interleaved Thought-Action-Observation loop to produce production-quality Verilog code from natural language specifications.

### Architecture

The framework is inspired by and implements approaches from these research papers:

- **[ReAct](https://arxiv.org/abs/2210.03629)**: Synergizing Reasoning and Acting in Language Models
- **[HDLFORGE](https://arxiv.org/html/2603.04646v1)**: Two-Stage Multi-Agent Framework with adaptive escalation
- **[VerilogCoder](https://arxiv.org/html/2408.08927v1)**: Graph-based planning and AST waveform tracing
- **[VeriMind](https://arxiv.org/abs/2503.16514)**: Reasoning-first agentic Verilog generation
- **[MAKER](https://arxiv.org/abs/2511.09030)**: Massively Decomposed Agentic Processes with focused microagents

### Key Features

- **ReAct Agent Engine**: Thought-Action-Observation cycle for reasoning and tool execution
- **Multi-Agent Pipeline**: Specialized microagents (Planner, Coder, Judge, Reflexion, Debug)
- **Vector Knowledge Base**: FAISS-based retrieval system for Verilog patterns and conventions
- **External Tools**: Syntax checking (iverilog/verilator), simulation, AST waveform tracing
- **Local LLM**: Runs entirely locally via Ollama (default: `gemma4:e4b`)
- **Two-Stage Escalation**: Adaptive escalation when primary solver stalls (HDLFORGE pattern)

## Installation

### Prerequisites

- Python 3.10+
- [Ollama](https://ollama.com/) installed and running
- `gemma4:e4b` model pulled in Ollama
- (Optional) `iverilog` or `verilator` for syntax checking

### Setup

```bash
# Create and activate virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Pull the LLM model
ollama pull gemma4:e4b

# (Optional) Install Verilog tools
sudo apt install iverilog verilator
```

## Usage

### CLI

```bash
# Generate Verilog from a specification
verilog-make "Create a 16-depth FIFO with 8-bit data width"

# Read specification from file
verilog-make --file spec.txt

# Use a different model
verilog-make -m codeqwen:7b "Create a 4-bit up counter with enable"

# Check Ollama connection
verilog-make --check

# List available tools
verilog-make list-tools

# Show knowledge base stats
verilog-make knowledge-stats
```

### Python API

```python
from verilog_maker import VerilogMaker

# Initialize the framework
vm = VerilogMaker(
    ollama_base_url="http://localhost:11434",
    model="gemma4:e4b",
    output_dir="output"
)

# Generate Verilog code
result = vm.generate("Create a 32-bit ALU with 8 operations")

if result.success:
    print(result.verilog_code)
    print(f"Saved to: {result.output_file}")
else:
    print(f"Generation issues: {result.error_messages}")
```

## Architecture

### ReAct Agent Engine

Each agent implements the ReAct loop:
1. **Thought**: LLM reasons about what to do next
2. **Action**: LLM selects and executes a tool
3. **Observation**: Tool returns result
4. **Repeat** until task completion or max steps

```
Thought: I need to check if the generated code has correct syntax
Action: check_syntax({"code": "module foo..."})
Observation: Syntax check passed
```

### Multi-Agent Pipeline

```
Specification
    ↓
[1] Knowledge Retrieval → Vector DB search for patterns
    ↓
[2] Planner Agent → Generate implementation strategies
    ↓
[3] Coder Agent → Synthesize Verilog from plan
    ↓
[4] Judge Agent → Validate syntax, lint, smoke test
    ↓
[5] Reflexion Agent → Fix identified issues
    ↓
[6] Debug Agent → Resolve functional failures
    ↓
Generated Verilog
```

### Vector Knowledge Base

FAISS-based semantic search over:
- **Code Snippets**: Module templates (FIFO, counter, ALU, FSM, etc.)
- **Design Patterns**: Reset conventions, pipelining, CDC, gray codes
- **Signal Conventions**: Naming, protocols (APB, AXI, valid/ready)
- **Verification**: Testbench patterns, self-checking patterns

### Tools

| Tool | Purpose | Dependency |
|------|---------|------------|
| `check_syntax` | Validate Verilog syntax | **Pure-Python checker** (always available) + iverilog/verilator (optional, higher accuracy) |
| `simulate` | Run simulation with testbench | iverilog (optional) |
| `debug` | AST waveform tracing | None |
| `retrieve_knowledge` | Search knowledge base | None |

#### Pure-Python Verilog Syntax Checker

The framework includes a self-contained `VerilogSyntaxCheckerPy` that validates Verilog code **without any external EDA tools**. It performs:

1. **Balanced delimiter check** — `( ) [ ] { } begin/end module/endmodule`
2. **Module structure validation** — matching module/endmodule pairs, port lists
3. **Statement-level parsing** — `always`, `assign`, `wire`, `reg`, `parameter`, `input/output/inout`, `if/else`, `case/endcase`, `for`, `while`
4. **Assignment style check** — warns on blocking (`=`) in sequential blocks
5. **Reset presence warning** — flags designs without explicit reset logic

```python
from verilog_maker.tools.verilog_checker_py import VerilogSyntaxCheckerPy

checker = VerilogSyntaxCheckerPy()
result = checker.execute(verilog_code_string)
print(result.success)        # True/False
print(result.content)        # Human-readable report
print(result.metadata)       # error_count, warning_count, etc.
```

## Configuration

Environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL |
| `VERILOG_MODEL` | `gemma4:e4b` | LLM model to use |
| `VERILOG_TEMPERATURE` | `0.7` | Sampling temperature |
| `VM_OUTPUT_DIR` | `output` | Output directory |
| `VM_LOG_LEVEL` | `INFO` | Logging level |

## Project Structure

```
verilog_maker/
├── agent/
│   ├── react_engine.py      # Core ReAct loop, ToolRegistry
│   ├── ollama_client.py     # Ollama LLM client
│   └── multi_agent.py       # Planner, Coder, Judge, etc.
├── tools/
│   └── verilog_tools.py     # Syntax, simulation, AST tracer
├── vector_db/
│   └── knowledge_base.py    # FAISS knowledge base
├── prompts/
│   └── templates.py         # System prompts for agents
├── config/
│   └── settings.py          # Configuration
├── framework.py             # Main orchestrator
├── cli.py                   # CLI entry point
└── output/                  # Generated Verilog files
```

## License

MIT
