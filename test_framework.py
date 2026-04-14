#!/usr/bin/env python
"""
Test script to verify the VerilogMaker framework.

Run with: source venv/bin/activate && python test_framework.py
"""

import sys
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")

def test_imports():
    """Test all imports."""
    print("=" * 60)
    print("TEST 1: Imports")
    print("=" * 60)
    
    from verilog_maker import (
        VerilogMaker, GenerationResult, PipelineStage,
        BaseReActAgent, Thought, Action, Observation,
        ActionType, ToolRegistry, VerilogKnowledgeBase
    )
    print("  All imports OK")
    return True

def test_knowledge_base():
    """Test knowledge base."""
    print("\n" + "=" * 60)
    print("TEST 2: Knowledge Base")
    print("=" * 60)
    
    from verilog_maker.vector_db.knowledge_base import VerilogKnowledgeBase
    
    kb = VerilogKnowledgeBase()
    kb.load_default_knowledge()
    
    print(f"  Documents loaded: {kb.size}")
    
    # Test search
    results = kb.search("Create a FIFO buffer with depth 16", k=3)
    print(f"  Search results: {len(results)}")
    for r in results[:2]:
        print(f"    - [{r['category']}] score={r['score']:.3f}")
    
    # Test category search
    results = kb.search_by_category(
        "FSM state machine",
        ["code_snippet", "pattern"],
        k_per_category=2
    )
    print(f"  Category search results: {len(results)}")
    
    print("  Knowledge base OK")
    return True

def test_tools():
    """Test tools."""
    print("\n" + "=" * 60)
    print("TEST 3: Tools")
    print("=" * 60)

    from verilog_maker.tools.verilog_tools import (
        VerilogSyntaxChecker, VerilogSimulator,
        ASTWaveformTracer, VerilogKnowledgeRetriever
    )
    from verilog_maker.tools.verilog_checker_py import VerilogSyntaxCheckerPy
    from verilog_maker.vector_db.knowledge_base import VerilogKnowledgeBase
    from verilog_maker.agent.react_engine import ToolRegistry, Observation

    # ── Pure-Python syntax checker (always available) ──
    py_checker = VerilogSyntaxCheckerPy()
    result = py_checker.execute("module test; endmodule")
    print(f"  Pure-Python checker available: True")
    print(f"  Pure-Python check: {'PASS' if result.success else 'FAIL'}")

    # ── iverilog syntax checker ──
    checker = VerilogSyntaxChecker(tool="iverilog")
    print(f"  iverilog available: {checker.available}")

    test_code = """module test #(parameter WIDTH = 8)(
    input wire clk,
    input wire rst_n,
    input wire [WIDTH-1:0] data_in,
    output reg [WIDTH-1:0] data_out
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            data_out <= {WIDTH{1'b0}};
        end else begin
            data_out <= data_in;
        end
    end
endmodule"""

    if checker.available:
        result = checker.execute(test_code)
        print(f"  iverilog syntax check: {'PASS' if result.success else 'FAIL'}")
        print(f"  Tool used: {result.metadata.get('tool', 'N/A')}")
    else:
        # Falls back to pure-Python checker
        result = checker.execute(test_code)
        print(f"  iverilog not available, fell back to pure-Python checker")
        print(f"  Fallback check: {'PASS' if result.success else 'FAIL'}")

    # ── verilator syntax checker ──
    verilator_checker = VerilogSyntaxChecker(tool="verilator")
    print(f"  verilator available: {verilator_checker.available}")
    if verilator_checker.available:
        result = verilator_checker.execute(test_code)
        print(f"  verilator lint check: {'PASS' if result.success else 'FAIL'}")
        print(f"  Tool used: {result.metadata.get('tool', 'N/A')}")

    # ── Simulator ──
    simulator = VerilogSimulator()
    print(f"  Simulator (iverilog) available: {simulator.available}")

    # ── AST tracer ──
    tracer = ASTWaveformTracer()
    result = tracer.execute(test_code, "data_out", 100)
    print(f"  AST tracer: {'PASS' if result.success else 'FAIL'}")
    print(f"  Dependencies found: {result.metadata.get('dependencies', [])}")

    # ── Knowledge retriever ──
    kb = VerilogKnowledgeBase()
    kb.load_default_knowledge()
    retriever = VerilogKnowledgeRetriever(kb)
    result = retriever.execute("counter module", k=3)
    print(f"  Knowledge retriever: {'PASS' if result.success else 'FAIL'}")
    print(f"  Results: {result.metadata.get('results_count', 0)}")

    # ── Tool registry ──
    registry = ToolRegistry()
    registry.register("check_syntax", checker)
    registry.register("retrieve_knowledge", retriever)
    print(f"  Tool registry tools: {registry.list_tools()}")

    print("  Tools OK")
    return True

def test_agents():
    """Test agent classes (without LLM calls)."""
    print("\n" + "=" * 60)
    print("TEST 4: Agent Classes")
    print("=" * 60)
    
    from verilog_maker.agent.react_engine import (
        Thought, Action, Observation, ActionType, ToolRegistry
    )
    from verilog_maker.agent.multi_agent import (
        PlannerAgent, CoderAgent, JudgeAgent,
        ReflexionAgent, DebugAgent
    )
    
    # Test Thought/Action/Observation creation
    thought = Thought("Testing", "next_step", 0.9)
    print(f"  Thought: {thought}")
    
    action = Action(ActionType.GENERATE_CODE, {"code": "test"}, "coder")
    print(f"  Action: {action}")
    
    obs = Observation(True, "Test result", {"key": "value"})
    print(f"  Observation: {obs}")
    
    print("  Agent classes OK")
    return True

def test_framework_initialization():
    """Test framework initialization (without LLM calls)."""
    print("\n" + "=" * 60)
    print("TEST 5: Framework Initialization")
    print("=" * 60)

    from verilog_maker.framework import VerilogMaker

    print("  Initializing VerilogMaker (this loads the knowledge base)...")
    try:
        vm = VerilogMaker(
            ollama_base_url="http://localhost:11434",
            model="gemma4:e4b",
            output_dir="output"
        )
        print("  Framework initialized OK")
        print(f"  Knowledge base size: {vm.knowledge_base.size}")
        print(f"  Available tools: {vm.tool_registry.list_tools()}")

        # Check Ollama connection
        if vm.check_ollama_connection():
            print("  Ollama connection: OK")
        else:
            print("  Ollama connection: NOT AVAILABLE (run 'ollama serve')")

        return True
    except Exception as e:
        print(f"  Framework init failed: {e}")
        return False


def test_verilog_checker_py():
    """Test the pure-Python Verilog syntax checker."""
    print("\n" + "=" * 60)
    print("TEST 6: Pure-Python Verilog Syntax Checker")
    print("=" * 60)

    from verilog_maker.tools.verilog_checker_py import VerilogSyntaxCheckerPy

    checker = VerilogSyntaxCheckerPy()

    # 6a: Valid module
    valid = """
module test(clk, rst_n, data_in, data_out);
    input clk, rst_n;
    input [7:0] data_in;
    output [7:0] data_out;
    reg [7:0] data_out;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) data_out <= 8'b0;
        else data_out <= data_in;
    end
endmodule
"""
    obs = checker.execute(valid)
    assert obs.success, f"Valid module should pass: {obs.content}"
    assert obs.metadata["error_count"] == 0
    print("  6a: Valid module — PASS")

    # 6b: Missing endmodule
    bad = """
module bad(clk, out);
    input clk;
    output out;
    reg out;
    always @(posedge clk) out <= 1;
"""
    obs = checker.execute(bad)
    assert not obs.success, "Missing endmodule should fail"
    assert obs.metadata["error_count"] > 0
    print(f"  6b: Missing endmodule — PASS (errors: {obs.metadata['error_count']})")

    # 6c: Unmatched bracket
    bracket = """
module bracket(clk, out);
    input clk;
    output [7:0 out;
    reg [7:0] out;
    always @(posedge clk) out <= 0;
endmodule
"""
    obs = checker.execute(bracket)
    assert not obs.success, "Unmatched bracket should fail"
    print(f"  6c: Unmatched bracket — PASS")

    # 6d: Blocking in sequential (warning, still passes)
    blocking = """
module blk(clk, rst_n, out);
    input clk, rst_n;
    output out;
    reg out;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) out <= 0;
        else out = 1;
    end
endmodule
"""
    obs = checker.execute(blocking)
    assert obs.success, "Blocking warning should still pass syntax"
    assert obs.metadata["warning_count"] > 0
    assert "Blocking" in obs.content
    print(f"  6d: Blocking in sequential — PASS (warnings: {obs.metadata['warning_count']})")

    # 6e: No reset (warning)
    no_reset = """
module no_rst(clk, out);
    input clk;
    output out;
    reg out;
    always @(posedge clk) out <= 1;
endmodule
"""
    obs = checker.execute(no_reset)
    assert obs.success
    assert obs.metadata["warning_count"] > 0
    assert "reset" in obs.content.lower()
    print(f"  6e: No reset warning — PASS")

    # 6f: Complex module (FIFO-like)
    complex_mod = """
module fifo #(parameter WIDTH = 8, parameter DEPTH = 16)(
    input clk, rst_n, write_en, read_en,
    input [WIDTH-1:0] write_data,
    output [WIDTH-1:0] read_data,
    output full, empty
);
    reg [WIDTH-1:0] read_data;
    reg full, empty;
    wire [WIDTH-1:0] write_data;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            read_data <= {WIDTH{1'b0}};
            full <= 1'b0;
            empty <= 1'b1;
        end else begin
            if (write_en && !full) begin
                full <= 1'b0;
            end
            if (read_en && !empty) begin
                empty <= 1'b0;
            end
        end
    end
endmodule
"""
    obs = checker.execute(complex_mod)
    assert obs.success
    print(f"  6f: Complex FIFO module — PASS")

    print("  Pure-Python Verilog checker OK")
    return True

def main():
    """Run all tests."""
    tests = [
        test_imports,
        test_knowledge_base,
        test_tools,
        test_agents,
        test_framework_initialization,
        test_verilog_checker_py,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            if test():
                passed += 1
            else:
                failed += 1
        except Exception as e:
            print(f"  FAILED: {e}")
            import traceback
            traceback.print_exc()
            failed += 1
    
    print("\n" + "=" * 60)
    print(f"RESULTS: {passed} passed, {failed} failed")
    print("=" * 60)
    
    return failed == 0

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
